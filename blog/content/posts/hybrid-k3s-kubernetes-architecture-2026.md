---
title: Architecting a Multi-Node Hybrid K3s Kubernetes Fleet on Oracle Cloud Always Free
description: Unifying OCI ARM64 Ampere and AMD64 Micro nodes into a multi-architecture K3s cluster with PostgreSQL 18, pgvector, SSO, and GitOps.
summary: Architecture of a 3-node multi-architecture K3s fleet on Oracle Cloud Always Free with nodeSelectors, OAuth2-Proxy SSO, and private VCN isolation.
author: Thang Hoang
date: 2026-08-24 18:40:00+07:00
lastmod: 2026-12-30 19:15:00+07:00
draft: false
showToc: true
TocOpen: false
categories:
- Cloud Architecture
- DevOps
tags:
- Kubernetes
- K3s
- Oracle Cloud
- DevOps
- Terraform
- PostgreSQL
- AI
- Architecture
---

How do you turn 3 separate Always Free cloud virtual machines into a resilient, production-grade, multi-architecture Kubernetes cluster capable of running high-performance relational databases, AI vector stores, lossless music streaming, and personal cloud storage?

In this post, I will break down the complete architecture of our newly deployed **3-Node Hybrid K3s Cluster** running on **Oracle Cloud Infrastructure (OCI)** under our custom domain [**`vinhthang.dev`**](https://vinhthang.dev).

---

## 🏛️ The 3-Node Cluster Topology

![Multi-Cloud K3s & Dual-Edge Architecture](/images/diagrams/multi-cloud-fleet.svg)

Oracle Cloud's Always Free tier offers an incredible set of compute resources:
- **2x AMD64 E2.1.Micro instances** (1 OCPU, 1 GB RAM each)
- **1x ARM64 Ampere A1 instance (`arm10`)** (originally provisioned at 2 OCPUs, 12 GB RAM). **Update.** We later [scaled `arm10` in place to `4 OCPUs / 24 GB RAM / 100 GB` at `$0/month`](/posts/upgrade-oracle-always-free-arm-4-ocpu-24gb-payg-zero-cost/). See the [original Ampere A1 provisioning guide](/posts/snagging-oracle-always-free-arm-ampere/) for the initial launch.
- **1x Reserved Static Public IPv4 Address**

Instead of treating these machines as isolated Docker boxes, we unified them into a cohesive fleet:

```
                          [ 🌐 Internet Traffic (*.vinhthang.dev) ]
                                            │
                                            ▼
                          ┌─────────────────────────────────────┐
                          │    amd10 (Edge Ingress Gateway)     │
                          │   Edge Domain: vinhthang.dev  │
                          │  • Caddy Reverse Proxy & Let's Encrypt│
                          │  • AdGuard Home DNS-over-TLS (853)  │
                          │  • Hugo PaperMod Tech Blog Engine   │
                          └──────────────────┬──────────────────┘
                                             │ Private Oracle VCN (10.0.0.0/16)
                    ┌────────────────────────┴────────────────────────┐
                    │                                                 │
                    ▼                                                 ▼
┌───────────────────────────────────────┐ ┌───────────────────────────────────────┐
│     arm10 (K3s Control Plane)         │ │     amd11 (K3s Worker Node)           │
│     ARM64 Ampere A1 (2 OCPU / 12GB)   │ │     AMD64 E2.1.Micro (1 OCPU / 1GB)   │
│ • K3s Control Plane & Scheduler       │ │ • K3s Agent / Worker                  │
│ • PostgreSQL 18.6 + pgvector 0.8.6    │ │ • Navidrome Music (45 GB FLAC disk)   │
│ • AnythingLLM AI Agent & Vector RAG   │ │ • FileBrowser Cloud Storage           │
│ • Memos AI Digital Notebook           │ │ • VietCalendar High-Speed Rust API    │
│ • Central Google OAuth2 SSO Gateway   │ └───────────────────────────────────────┘
└───────────────────────────────────────┘
```

---

## 🚀 Key Architectural Innovations

### 1. Heterogeneous Multi-Architecture Scheduling (`arm64` + `amd64`)
Our K3s cluster seamlessly schedules containers across both CPU architectures using Kubernetes node selectors:
* **ARM64 Workloads (`arm10`)**: Heavy compute, AI vector processing, and memory-intensive databases (`PostgreSQL 18`, `AnythingLLM`, `Memos`, `oauth2-proxy`).
* **AMD64 Workloads (`amd11`)**: I/O-bound storage services and x86-native binaries (`Navidrome`, `FileBrowser`, `VietCalendar`).

```yaml
# Example: Targeting AMD64 storage node in Kubernetes
spec:
  nodeSelector:
    kubernetes.io/hostname: amd11
    kubernetes.io/arch: amd64
```

---

### 2. State-of-the-Art PostgreSQL 18.6 with `pgvector 0.8.6`
At the heart of the cluster lies **PostgreSQL 18.6** paired with **`pgvector 0.8.6`** running natively on `arm10`:
* **Asynchronous Direct I/O (AIO)**: Non-blocking disk reads for fast vector retrieval.
* **64-bit Transaction IDs**: Eliminates transaction wraparound freezes permanently.
* **Unified Database Stores**: Backs Memos (`memos`), user analytics (`vietcalendar`), and custom AI embedding collections (`vector_db`).

---

### 3. Centralized Google OAuth2 Single Sign-On (SSO)
Rather than placing separate auth proxies on every microservice, we built a **Central Forward-Auth Gateway** (`auth.vinhthang.dev`):
* Caddy checks session cookies with `forward_auth` against `oauth2-proxy` running in K3s.
* A single Google login issues a shared wildcard cookie for **`.vinhthang.dev`**.
* Logging in once unlocks **`files.vinhthang.dev`**, **`ai.vinhthang.dev`**, and **`memos.vinhthang.dev`** with zero repeated prompts.

---

### 4. Lossless Audio & Cloud Storage Preserved via `hostPath`
Our 45 GB lossless FLAC music library and persistent storage were preserved without data migration by leveraging Kubernetes `hostPath` volume mounts on `amd11`:
* **Navidrome** directly streams from `/opt/navidrome/music`.
* **FileBrowser** provides web-based file management over `/srv/Music`.

---

## 🛠️ Unified Multi-Cluster Management

From our development workstation, we unified management across **50 Kubernetes clusters** inside a single `~/.kube/config`:
* `oci-k3s` (Our Oracle Cloud fleet)
* `asgard.local` & `unicron.local` (Local bare-metal clusters)
* 47 live Google Kubernetes Engine (GKE) clusters across enterprise projects.

```bash
# Switch to Oracle Cloud K3s cluster in 1 command:
kubectl get nodes -o wide --context oci-k3s
```

---

## 🌐 Live Production Service Directory

All services are publicly live under our newly registered custom domain:

| Service | Endpoint | Description |
| :--- | :--- | :--- |
| **📝 Tech Blog** | [**`vinhthang.dev`**](https://vinhthang.dev) | Static Hugo site served with Brotli/Zstandard |
| **🤖 AnythingLLM** | [**`ai.vinhthang.dev`**](https://ai.vinhthang.dev) | Autonomous AI Agent & Document RAG |
| **📝 Memos** | [**`memos.vinhthang.dev`**](https://memos.vinhthang.dev) | PostgreSQL-backed AI Journal & Notes |
| **🎵 Navidrome** | [**`music.vinhthang.dev`**](https://music.vinhthang.dev) | Subsonic FLAC Lossless Music Streaming |
| **📁 FileBrowser** | [**`files.vinhthang.dev`**](https://files.vinhthang.dev) | Google SSO Cloud Storage |
| **🔌 VietCalendar API** | [**`api.vinhthang.dev`**](https://api.vinhthang.dev) | Axum Rust Lunar Calendar Engine |
| **🛡️ AdGuard Home** | [**`adguard.vinhthang.dev`**](https://adguard.vinhthang.dev) | Private DNS-over-TLS (Port 853) |

---

## December 2026 Fleet Hardening Update (`ADR-0069` – `ADR-0072`)

Since this initial launch post, the live K3s fleet has evolved through four production hardening milestones—still at **`$0/month`**:

* **Host Perimeter `firewalld` Lockdown (`ADR-0069`)**: Locked `arm10` and `amd11` public zones (stripping direct internet SSH and open ports while trusting VCN/WireGuard/K3s CIDRs) and hardened `agy-proxy` with bearer authentication and `agy v1.6.0` (`gemini-helium-medium`) models.
* **4-Tier `$0/mo` Storage & 3-2-1 Off-Box Backups (`ADR-0070`)**: Bounded Kubelet image GC (`70%/55%`), pod logs (`5Mi × 2`), `journald`, and `emptyDir.sizeLimit`, dropped ~52k unused API-server/etcd histogram series in `vmagent`, and moved `CronJob/nightly-fleet-backup` off `arm10` onto **`amd11` NFSv4.2** (7d) + **OCI Always Free Object Storage** (14d via write-only PAR).
* **Read-Only `agy` Isolation & `gce10` Hygiene (`ADR-0071`)**: Switched `review-server` host mounts (`agy` + `.gemini`) to `readOnly: true` with a bounded `1Gi` `/tmp` `emptyDir`, and reclaimed `>2.3 GiB` on `gce10` while pinning companion Podman services by `@sha256`.
* **OpenViking `v0.6.0` Upgrade (`ADR-0072`)**: Upgraded our self-hosted agent context database to `ghcr.io/volcengine/openviking:v0.6.0` and retired the legacy `sitecustomize.py` async-embed monkey-patch.

---

*Co-authored with prompt engineering and pair-programming using Google Antigravity.*

> **Related in the Series:** [Lightweight VictoriaMetrics & VictoriaLogs Observability](/posts/complete-observability-stack-metrics-logs-traces-2026/) · [Self-Hosted AnythingLLM + pgvector + agy CLI](/posts/self-hosted-ai-agent-architecture/) · [Expanding to GCP Always Free (`gce10`)](/posts/gcp-always-free-oracle-linux-10-cross-cloud/) · [Lessons From the Tailscale Hybrid K3s Failure](/posts/the-tailscale-k3s-hybrid-cloud-failure/)
