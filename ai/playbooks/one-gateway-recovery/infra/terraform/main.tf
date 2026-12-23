terraform {
  required_version = ">= 1.5.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
  }

  # 상태 파일 백엔드: 기본은 local(terraform.tfstate, 커밋 금지, .gitignore 대상)이다.
  # 무료 한도 내 소형 GCS 버킷으로 옮기려면 아래 주석을 풀고 버킷 이름을 채운다.
  # 계정 합산 무료 한도·요금은 GCS 공식 가격 페이지에서 확인한다.
  # backend "gcs" {
  #   bucket = "<TFSTATE_BUCKET_NAME>"
  #   prefix = "one-gateway/state"
  # }
}

provider "google" {
  project = var.project_id
  region  = var.region
  zone    = var.zone
}

data "google_compute_image" "boot" {
  family  = var.boot_image_family
  project = var.boot_image_project
}

# 고정 외부 IP: VM 을 replace 해도 같은 IP 를 붙여 Cloudflare DNS 를 바꾸지 않는다.
# 주의: 미사용 상태로 남기면 사용 중($0.005/시간)보다 비싼 $0.010/시간이 과금된다.
resource "google_compute_address" "gateway" {
  name         = "${var.instance_name}-ip"
  region       = var.region
  address_type = "EXTERNAL"
}

# 프로젝트 역할을 붙이지 않는 전용 서비스 계정(최소 권한).
resource "google_service_account" "gateway" {
  account_id   = "${var.instance_name}-sa"
  display_name = "one-gateway VM (no project roles)"
}

resource "google_compute_instance" "gateway" {
  name                      = var.instance_name
  machine_type              = var.machine_type
  zone                      = var.zone
  tags                      = ["one-gateway"]
  allow_stopping_for_update = true

  labels = {
    role    = "one-gateway"
    managed = "terraform"
  }

  boot_disk {
    initialize_params {
      image = data.google_compute_image.boot.self_link
      size  = var.boot_disk_size_gb
      type  = "pd-balanced"
    }
  }

  network_interface {
    network = "default"
    access_config {
      nat_ip = google_compute_address.gateway.address
    }
  }

  service_account {
    email  = google_service_account.gateway.email
    scopes = ["logging-write", "monitoring-write"]
  }

  # 비밀값(infra/.env)은 메타데이터·저장소에 넣지 않는다.
  metadata = {
    repo_url         = var.repo_url
    repo_ref         = var.repo_ref
    compose_dir      = var.compose_dir
    "enable-oslogin" = "TRUE"
  }

  metadata_startup_script = file("${path.module}/startup.sh")

  # 앱 사망은 Docker 가 재시작하고, 설정 꼬임은 git revert, VM/디스크 고장은
  # `terraform apply -replace=google_compute_instance.gateway` 로 복구한다.
}

# 80/443 만 공개한다. 그 밖의 인바운드는 GCP 기본 암시적 거부 규칙으로 막힌다.
resource "google_compute_firewall" "web" {
  name        = "${var.instance_name}-allow-web"
  network     = "default"
  description = "HTTP/HTTPS to one-gateway only"

  allow {
    protocol = "tcp"
    ports    = ["80", "443"]
  }

  source_ranges = ["0.0.0.0/0"]
  target_tags   = ["one-gateway"]
}

# SSH 는 기본적으로 IAP TCP 전달 범위(35.235.240.0/20)에서만 허용한다.
# 운영자 CIDR 로 좁힐 때는 ssh_source_ranges 를 바꾼다. 0.0.0.0/0 은 validation 에서 거부한다.
resource "google_compute_firewall" "ssh" {
  count       = length(var.ssh_source_ranges) > 0 ? 1 : 0
  name        = "${var.instance_name}-allow-ssh"
  network     = "default"
  description = "SSH from IAP range or operator CIDR"

  allow {
    protocol = "tcp"
    ports    = ["22"]
  }

  source_ranges = var.ssh_source_ranges
  target_tags   = ["one-gateway"]
}

# ---------------------------------------------------------------- 사설 Worker VM (FinOps 멀티 VM 확장, 기본 비활성)

# 프로젝트 역할을 붙이지 않는 Worker 전용 서비스 계정(최소 권한).
resource "google_service_account" "worker" {
  count        = var.enable_private_worker ? 1 : 0
  account_id   = "${var.worker_instance_name}-sa"
  display_name = "one-gateway private worker VM (no project roles)"
}

# 같은 존(var.zone)의 사설 Worker VM. 외부 IPv4 없이 두어 추가 IP 비용 $0 이고,
# 게이트웨이에서 사설 IP(10.x.x.x)로 접근하는 VM↔VM 같은 존 트래픽도 $0 이다.
# 주의: Worker 가 외부 인터넷(docker pull, GitHub, LLM API)에 직접 나가야 하면 Cloud NAT 가 필요하다.
# Cloud NAT 는 VM 1대당 $0.0014/h(32대 초과 시 상한 $0.044/h) + 처리량 $0.045/GiB + NAT 외부 IP $0.005/h 가 붙는다.
# 외부 호출이 필요 없는 내부 서비스는 NAT $0 로 두고 게이트웨이를 거친다.
resource "google_compute_instance" "worker" {
  count = var.enable_private_worker ? 1 : 0

  name                      = var.worker_instance_name
  machine_type              = var.worker_machine_type
  zone                      = var.zone
  tags                      = ["one-gateway-worker"]
  allow_stopping_for_update = true

  labels = {
    role    = "one-gateway-worker"
    managed = "terraform"
  }

  boot_disk {
    initialize_params {
      image = data.google_compute_image.boot.self_link
      size  = var.boot_disk_size_gb
      type  = "pd-balanced"
    }
  }

  # 외부 IPv4 를 붙이는 access_config 블록을 두지 않는다(추가 IP 비용 $0).
  network_interface {
    network = "default"
  }

  # worker_spot 기본값 true = Spot(FinOps). Spot 은 자동 재시작이 불가능하므로 preemption 시 STOP.
  scheduling {
    provisioning_model          = var.worker_spot ? "SPOT" : "STANDARD"
    automatic_restart           = var.worker_spot ? false : true
    instance_termination_action = var.worker_spot ? "STOP" : null
  }

  service_account {
    email  = google_service_account.worker[0].email
    scopes = ["logging-write", "monitoring-write"]
  }

  # 비밀값(infra/.env)은 메타데이터·저장소에 넣지 않는다.
  metadata = {
    repo_url         = var.repo_url
    repo_ref         = var.repo_ref
    compose_dir      = var.worker_compose_dir
    "enable-oslogin" = "TRUE"
  }

  metadata_startup_script = file("${path.module}/startup.sh")
}

# Worker 는 IAP TCP 전달 범위(또는 ssh_source_ranges)의 22 번만 허용한다. 외부 공개 포트는 열지 않는다.
# 게이트웨이→Worker 같은 존 사설 IP 통신은 default VPC 의 default-allow-internal 이 허용한다.
resource "google_compute_firewall" "worker_ssh" {
  count       = var.enable_private_worker ? 1 : 0
  name        = "${var.worker_instance_name}-allow-ssh"
  network     = "default"
  description = "SSH to private worker from IAP range or operator CIDR"

  allow {
    protocol = "tcp"
    ports    = ["22"]
  }

  source_ranges = var.ssh_source_ranges
  target_tags   = ["one-gateway-worker"]
}
