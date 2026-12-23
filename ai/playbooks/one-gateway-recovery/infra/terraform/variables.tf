variable "project_id" {
  description = "GCP 프로젝트 ID. terraform.tfvars 에서 <PROJECT_ID> 자리를 채운다."
  type        = string
}

variable "region" {
  description = "게이트웨이 VM 과 고정 외부 IP 를 둘 리전"
  type        = string
  default     = "asia-northeast3"
}

variable "zone" {
  description = "게이트웨이 VM 을 둘 존"
  type        = string
  default     = "asia-northeast3-a"
}

variable "instance_name" {
  description = "게이트웨이 VM 과 파생 리소스 이름의 접두사"
  type        = string
  default     = "one-gateway"
}

variable "machine_type" {
  description = "1-Gateway 전용 소형 VM. 기본 e2-small"
  type        = string
  default     = "e2-small"
}

variable "enable_private_worker" {
  description = "(FinOps 멀티 VM) 같은 존에 외부 IPv4 없는 사설 Worker VM 을 추가 생성할지 여부. 기본 false"
  type        = bool
  default     = false
}

variable "worker_instance_name" {
  description = "사설 Worker VM 과 파생 리소스 이름의 접두사 (서비스 계정 -sa 접미사 포함 30자 이하)"
  type        = string
  default     = "one-gateway-worker"
}

variable "worker_machine_type" {
  description = "사설 Worker VM 기계 유형. 기본 e2-small"
  type        = string
  default     = "e2-small"
}

variable "worker_spot" {
  description = "사설 Worker VM 을 Spot(선점형)으로 띄울지 여부. 기본 true(FinOps). false 면 On-demand(automatic_restart)"
  type        = bool
  default     = true
}

variable "worker_compose_dir" {
  description = "Worker VM 부팅 시 기동할 compose 폴더 상대 경로"
  type        = string
  default     = "ai/playbooks/one-gateway-recovery/infra/gateway"
}

variable "repo_url" {
  description = "부팅 시 clone 할 설정 저장소 URL. terraform.tfvars 에서 <GITHUB_OWNER>/<REPO> 자리를 채운다."
  type        = string
}

variable "repo_ref" {
  description = "저장소에서 checkout 할 브랜치·태그"
  type        = string
  default     = "main"
}

variable "compose_dir" {
  description = "저장소 안의 gateway compose 폴더 상대 경로"
  type        = string
  default     = "ai/playbooks/one-gateway-recovery/infra/gateway"
}

variable "ssh_source_ranges" {
  description = "SSH(22) 허용 CIDR 목록. 기본은 IAP TCP 전달 공식 범위 35.235.240.0/20 뿐이다. 비우면 SSH 규칙을 만들지 않는다."
  type        = list(string)
  default     = ["35.235.240.0/20"]

  validation {
    condition     = !contains(var.ssh_source_ranges, "0.0.0.0/0")
    error_message = "SSH 를 0.0.0.0/0 에 열지 않는다. IAP 범위(35.235.240.0/20)나 운영자 CIDR 로 제한한다."
  }
}

variable "boot_disk_size_gb" {
  description = "부팅 디스크 크기(GiB)"
  type        = number
  default     = 20
}

variable "boot_image_project" {
  description = "부팅 이미지 프로젝트"
  type        = string
  default     = "debian-cloud"
}

variable "boot_image_family" {
  description = "부팅 이미지 패밀리 (Debian/Ubuntu 예시: debian-12, ubuntu-2404-lts-amd64)"
  type        = string
  default     = "debian-12"
}
