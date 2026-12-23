output "gateway_public_ip" {
  description = "Cloudflare DNS A 레코드에 넣을 고정 외부 IP 주소"
  value       = google_compute_address.gateway.address
}

output "gateway_instance_name" {
  description = "게이트웨이 VM 이름"
  value       = google_compute_instance.gateway.name
}

output "gateway_zone" {
  description = "게이트웨이 VM 존"
  value       = var.zone
}

output "github_actions_vars" {
  description = "Tier 1 배포 자동화가 쓸 변수 예시(값은 플레이스홀더를 그대로 둔다)"
  value = {
    GATEWAY_VM_NAME = google_compute_instance.gateway.name
    GATEWAY_ZONE    = var.zone
    GATEWAY_IP      = google_compute_address.gateway.address
  }
}

output "ssh_command" {
  description = "IAP 터널을 통한 SSH 접속 예시 명령"
  value       = "gcloud compute ssh ${google_compute_instance.gateway.name} --zone ${var.zone} --tunnel-through-iap"
}
