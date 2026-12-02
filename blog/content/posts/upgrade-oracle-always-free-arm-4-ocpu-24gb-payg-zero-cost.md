---
title: "Upgrading Oracle Cloud Always Free ARM64 from 2 OCPU / 12 GB to 4 OCPU / 24 GB at $0/Month"
description: "Short, safe playbook to scale an OCI Ampere A1 VM from 2 OCPU / 12 GB to 4 OCPU / 24 GB and 100 GB disk on PAYG with a hard $0/month quota lock."
summary: "How to bypass Out of host capacity on OCI Free Tier by switching to PAYG, locking root Compartment Quotas first so your bill cannot exceed $0, and scaling to 4 OCPUs, 24 GB RAM, and 100 GB disk."
author: "Thang Hoang"
date: "2026-12-02T10:25:00+07:00"
draft: false
showToc: true
TocOpen: false
categories: ["Cloud Infrastructure", "DevOps"]
tags: ["Oracle Cloud", "OCI", "ARM64", "Ampere A1", "Always Free", "Terraform", "Kubernetes"]
---

If you previously followed our [OCI ARM64 provisioner guide](/posts/snagging-oracle-always-free-arm-ampere/) and settled for **`2 OCPUs / 12 GB RAM`** just to beat `Out of host capacity`, here is the cleanest way to unlock the full **`4 OCPUs / 24 GB RAM` + `100 GB` disk** ceiling—without paying a cent and without risking a surprise cloud bill.

## Why You're Stuck at `2 OCPU / 12 GB` (And Why PAYG Fixes It)

On a pure Free Tier account, OCI restricts you to a heavily oversubscribed capacity pool where resizing to `4 OCPUs / 24 GB` in Tokyo, Singapore, or Ashburn almost always fails.

Upgrading your tenancy to **Pay-As-You-Go (`PAYG`)** unlocks the full regional capacity pool while preserving the **exact same Always Free monthly allowance**:
* **Ampere A1 Compute:** First **`3,000 OCPU-hours` + `18,000 GB-hours` per month** are **`$0.00/month`**—which equals **`4 OCPUs` and `24 GB RAM` running 24/7** (`4 × 744h < 3,000` and `24 × 744h < 18,000`).
* **Block & Boot Storage:** First **`200 GB`** across the tenancy is **`$0.00/month`**.

The catch: **PAYG removes the hard Free Tier ceiling** (your limits jump to hundreds of OCPUs). The trick is to **lock your tenancy quotas first** so OCI's API rejects any accidental scale-up above `$0.00`.

```mermaid
flowchart LR
    A["Upgrade Tenancy to PAYG"] --> B["1. Lock Root Compartment Quotas<br/>(4 OCPU / 24 GB / 200 GB)"]
    B --> C["2. Resize In-Place<br/>(2 OCPU / 12 GB -> 4 OCPU / 24 GB)"]
    C --> D["3. Expand Boot Disk Online<br/>(47 GB -> 100 GB, Zero Reboot)"]
```

---

## Trick 1 — Lock Root Compartment Quotas *Before* Resizing

Before touching any VM shape, create a **Compartment Quota** policy (`always-free-payg-guardrail`) in your root tenancy (`Governance & Administration → Tenancy Management → Quotas`) or codify it in Terraform:

```hcl
resource "oci_limits_quota" "always_free_guardrail" {
  compartment_id = var.tenancy_ocid
  name           = "always-free-payg-guardrail"
  description    = "Hard lock on Compute A1 and Block Storage to keep OCI Always Free PAYG at $0/mo"
  statements = [
    "set compute-core quota standard-a1-core-count to 4 in tenancy",
    "set compute-memory quota standard-a1-memory-count to 24 in tenancy",
    "set block-storage quota total-storage-gb to 200 in tenancy",
  ]
}
```

Once active, any Terraform run, CLI call, or Console click that tries to allocate a 5th Ampere core, 25th GB of RAM, or 201st GB of disk is rejected at the API admission layer.

> **Gotcha (Quota Counter Offset):** On some Free-Tier-to-PAYG upgraded tenancies, OCI's internal `standard-a1-*` quota counter excludes the `1 OCPU / 6 GB` Free Tier baseline (showing `3` cores / `18` GB used for a `4 OCPU / 24 GB` VM). Check **Governance → Limits, Quotas and Usage** right after resizing and tighten those two statements if needed until **`Available = 0`**.

---

## Trick 2 — Resize In-Place (`2x` CPU, `2x` RAM & `2x` Network Speed)

You do **not** need to terminate or recreate your VM. In the OCI Console (**Instance Details → More Actions → Edit → Edit Shape**) or in Terraform:

```hcl
resource "oci_core_instance" "arm10" {
  # ... compartment_id, availability_domain, source_details ...
  shape = "VM.Standard.A1.Flex"

  shape_config {
    ocpus         = 4
    memory_in_gbs = 24
  }

  preserve_boot_volume = true
  lifecycle {
    prevent_destroy = true
  }
}
```

* **Downtime:** Applying the resize triggers one clean **`~60–90s` in-place reboot**.
* **Hidden Bonus:** OCI scales Ampere A1 VNIC bandwidth at **`1 Gbps per OCPU`**—so upgrading from `2` to `4` OCPUs automatically doubles your network ceiling from **`2 Gbps` to `4 Gbps`** at `$0.00/month`.

---

## Trick 3 — Expand Your Boot Volume to `100 GB` Online (Zero Reboot)

If your ARM node shares a tenancy with two `47 GB` Always Free AMD Micro VMs (`amd10` + `amd11`), you still have **`106 GB`** of free storage headroom inside the `200 GB` limit (`47 + 47 + 100 = 194 GB`, leaving a `6 GB` buffer).

1. Increase `boot_volume_size_in_gbs = 100` (keep default **`10 VPUs/GB` Balanced**—never `20+` High Performance).
2. Rescan the SCSI block device and grow the LVM/XFS root filesystem live on Oracle Linux without rebooting:

```bash
echo 1 | sudo tee /sys/class/block/sda/device/rescan
sudo /usr/libexec/oci-growfs -y
df -h /
```

---

## Quick `$0.00/Month` PAYG Safety Checklist

| Resource | Hard Always Free Limit | Trap That Triggers a Bill |
| :--- | :--- | :--- |
| **Ampere A1 Compute** | `4 OCPUs` + `24 GB RAM` total across all A1 VMs | Leaving an old `1 OCPU` test A1 VM running alongside a `4 OCPU` VM |
| **Block / Boot Volumes** | `200 GB` total (`10 VPUs/GB` Balanced) | Turning VPUs up to `20+`, or keeping unattached backup boot volumes |
| **Outbound Egress** | `10 TB/month` free | Provisioning a paid NAT Gateway or extra Flexible Load Balancer (`>10 Mbps`) |
| **Billing Safety Net** | OCI **Cost Management → Budgets** (`$1` alert) | Skipping a `$1` email alert after switching to PAYG |

Lock the quota first, resize once, and enjoy a `4 OCPU / 24 GB / 100 GB` production node at **`$0.00/month`**.
