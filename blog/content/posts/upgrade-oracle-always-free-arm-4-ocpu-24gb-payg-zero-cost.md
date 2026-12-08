---
title: "Upgrading Oracle Cloud Always Free ARM64 from 2 OCPU / 12 GB to 4 OCPU / 24 GB at $0/Month"
description: "Scale an OCI Ampere A1 VM from 2 OCPU / 12 GB to 4 OCPU / 24 GB and 100 GB disk within PAYG free allowances, with root quotas for compute and storage."
summary: "Switch to OCI PAYG, set root quotas for Ampere A1 compute and block storage, and resize to 4 OCPUs, 24 GB RAM, and 100 GB disk within the paid tenancy's free allowances."
author: "Thang Hoang"
date: "2026-12-02T10:25:00+07:00"
lastmod: "2026-12-08T15:30:00+07:00"
draft: false
showToc: true
TocOpen: false
categories: ["Cloud Infrastructure", "DevOps"]
tags: ["Oracle Cloud", "OCI", "ARM64", "Ampere A1", "Always Free", "Terraform", "Kubernetes"]
faq:
  - question: "Does upgrading to OCI PAYG stop Always Free idle instance reclamation?"
    answer: "Yes. Upgrading to PAYG takes the tenancy out of the Free Tier idle compute reclamation policy. Eligible resources still cost $0.00/month while all usage stays within the paid tenancy's free allowances."
  - question: "Why did Oracle Cloud charge $100 when upgrading to PAYG, and is it refunded?"
    answer: "The pending $100 is a temporary credit-card authorization to verify your payment method. Oracle reverses it immediately, and your issuer releases the hold. Allow 1–5 business days as an estimate, since the issuer controls the timing. Oracle requires a supported card for verification and billing and rejects prepaid and virtual debit cards under its payment policy."
  - question: "How do I expand an OCI Always Free boot volume to 100 GB online on Ubuntu vs. Oracle Linux?"
    answer: "Set the attached boot volume to 100 GB in OCI, then rescan the disk in the guest. On Ubuntu aarch64 with ext4, confirm the root partition with lsblk, then use growpart and resize2fs. On Oracle Linux, use oci-growfs. You can do both online."
  - question: "How do I guarantee a $0.00/month bill on Oracle Cloud PAYG?"
    answer: "Keep all usage within the paid tenancy's free allowances. Apply the always-free-payg-guardrail root quota to cap A1 compute and block storage, check other services separately, and set a $1 budget alert. The quota protects the named resources and the budget sends alerts. A tenancy-wide spending cap requires controls beyond this quota."
---

If you followed our [OCI ARM64 provisioner guide](/posts/snagging-oracle-always-free-arm-ampere/) to land a **`2 OCPUs / 12 GB RAM`** instance, you can resize it in place to **`4 OCPUs / 24 GB RAM` + `100 GB` disk** within the free allowances on PAYG.

## Why You're Stuck at `2 OCPU / 12 GB` (And Why PAYG Fixes It)

On a pure Free Tier account, Oracle documents an A1 allowance equivalent to `2 OCPUs / 12 GB RAM` running 24/7. Host capacity can also be tight for eligible shapes. [OCI Always Free resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm#compute)

Upgrading your tenancy to **Pay-As-You-Go (`PAYG`)** gives you access to paid capacity and the following free allowances. Host availability still varies by region and availability domain. [OCI price list](https://www.oracle.com/cloud/price-list/#compute)

* **Ampere A1 Compute:** First **`3,000 OCPU-hours` + `18,000 GB-hours` per month** are **`$0.00/month`**—which equals **`4 OCPUs` and `24 GB RAM` running 24/7** (`4 × 744h < 3,000` and `24 × 744h < 18,000`).
* **Block & Boot Storage:** First **`200 GB`** across the tenancy is **`$0.00/month`**.

PAYG lets you provision resources beyond the free allowances. **Set root quotas before resizing** so OCI rejects requests above your configured limits for A1 compute and block storage.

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

On **Ubuntu `aarch64` with an `ext4` root filesystem**, run the following if your boot disk is `/dev/sda`. After rescanning, check that `lsblk` shows the new disk size and identify the partition mounted at `/`. The last line assumes `/dev/sda1` is the `ext4` root partition. Substitute the actual partition number and device path if they differ.

```bash
echo 1 | sudo tee /sys/class/block/sda/device/rescan
lsblk -o NAME,SIZE,FSTYPE,MOUNTPOINTS
sudo growpart /dev/sda 1 && sudo resize2fs /dev/sda1
```

---

## Trick 4 — Stop OCI "Idle Compute Resource" Reclamation on PAYG

Oracle may reclaim an idle Free Tier instance when its 95th-percentile CPU utilization and network utilization are below `20%` over a 7-day window. For `A1.Flex`, memory utilization must also be below `20%`. [OCI idle compute policy](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm#compute__idleinstances)

Upgrading to **PAYG** takes the tenancy out of that Free Tier idle reclamation policy. The `always-free-payg-guardrail` root quota keeps A1 compute and block storage allocations within the free limits for this setup. The monthly bill stays at **`$0.00/month`** when all usage is within the paid tenancy's free allowances.

---

## Quick `$0.00/Month` PAYG Safety Checklist

| Resource | Hard Always Free Limit | Trap That Triggers a Bill |
| :--- | :--- | :--- |
| **Ampere A1 Compute** | `4 OCPUs` + `24 GB RAM` total across all A1 VMs | Leaving an old `1 OCPU` test A1 VM running alongside a `4 OCPU` VM |
| **Block / Boot Volumes** | `200 GB` total (`10 VPUs/GB` Balanced) | Turning VPUs up to `20+`, or keeping unattached backup boot volumes |
| **Outbound Egress** | `10 TB/month` free | Provisioning a paid NAT Gateway or extra Flexible Load Balancer (`>10 Mbps`) |
| **Billing Safety Net** | OCI **Cost Management → Budgets** (`$1` alert) | Skipping a `$1` email alert after switching to PAYG |

## Frequently Asked Questions

### Does upgrading to OCI PAYG stop Always Free idle instance reclamation?

Yes. Upgrading to PAYG takes the tenancy out of the Free Tier idle compute reclamation policy. Eligible resources still cost $0.00/month while all usage stays within the paid tenancy's free allowances.

### Why did Oracle Cloud charge $100 when upgrading to PAYG, and is it refunded?

The pending $100 is a temporary credit-card authorization to verify your payment method. Oracle reverses it immediately, and your issuer releases the hold. Allow 1–5 business days as an estimate, since the issuer controls the timing. Oracle requires a supported card for verification and billing and rejects prepaid and virtual debit cards under its payment policy.

[OCI account upgrades and payment methods](https://docs.oracle.com/en-us/iaas/Content/Billing/Tasks/changingpaymentmethod.htm) · [OCI accepted card types](https://www.oracle.com/cloud/free/faq/)

### How do I expand an OCI Always Free boot volume to 100 GB online on Ubuntu vs. Oracle Linux?

Set the attached boot volume to 100 GB in OCI, then rescan the disk in the guest. On Ubuntu aarch64 with ext4, confirm the root partition with lsblk, then use growpart and resize2fs. On Oracle Linux, use oci-growfs. You can do both online.

### How do I guarantee a $0.00/month bill on Oracle Cloud PAYG?

Keep all usage within the paid tenancy's free allowances. Apply the always-free-payg-guardrail root quota to cap A1 compute and block storage, check other services separately, and set a $1 budget alert. The quota protects the named resources and the budget sends alerts. A tenancy-wide spending cap requires controls beyond this quota.

> **Oracle Cloud Always Free `$0` Production Series**
>
> 1. [Build a production cloud on an AMD Micro VM](/posts/building-my-always-free-cloud/)
> 2. [Provision an ARM64 Ampere A1 instance](/posts/snagging-oracle-always-free-arm-ampere/)
> 3. [Resize Ampere A1 on quota-locked PAYG](/posts/upgrade-oracle-always-free-arm-4-ocpu-24gb-payg-zero-cost/) (this post)
> 4. [Build a hybrid K3s fleet](/posts/hybrid-k3s-kubernetes-architecture-2026/)
