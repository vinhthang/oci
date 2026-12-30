---
title: "Oracle Cloud Always Free ARM64 'Out of Host Capacity' Fix: Python SDK Auto-Provisioner & PAYG Bypass"
description: "Fix OCI 'Out of host capacity' for VM.Standard.A1.Flex with a Python SDK auto-provisioner or a quota-locked PAYG upgrade within the $0/month allowance."
summary: "Why OCI Ampere A1 launches hit capacity errors, how Python SDK polling landed a 2 OCPU / 12 GB VM, and when quota-locked PAYG can get you to 4 OCPUs / 24 GB."
author: Thang Hoang
date: 2026-08-24 18:45:00+07:00
lastmod: "2026-12-08T15:30:00+07:00"
draft: false
showToc: true
TocOpen: false
categories:
- Cloud Infrastructure
- DevOps
tags:
- Oracle Cloud
- OCI
- ARM64
- Ampere A1
- Python
- DevOps
- Automation
- Always Free
faq:
  - question: "Why does Oracle Cloud say 'Out of host capacity' for VM.Standard.A1.Flex?"
    answer: "OCI has no available A1 host capacity for the requested shape in that availability domain. Try another availability domain in your home region, request a smaller shape, or retry after a delay."
  - question: "Does upgrading an Oracle Cloud account to PAYG fix 'Out of host capacity' at $0/month?"
    answer: "PAYG can give you access to a larger capacity pool, and A1 usage within the paid tenancy's free allowance costs $0. Host availability still varies. Set root compartment quotas and check your tenancy's allowance before resizing."
  - question: "What polling interval avoids HTTP 429 rate limits when auto-provisioning OCI Ampere A1?"
    answer: "Start with 30 seconds between capacity retries. This script waits 60 seconds after HTTP 429. Increase the delay if throttling persists and honor Retry-After when OCI provides it."
---

If you have ever tried to launch an **ARM64 Ampere A1 Flex** compute instance on **Oracle Cloud Infrastructure (OCI) Always Free**, you have almost certainly encountered this dreaded error message:

> `500-InternalError: Out of host capacity for shape VM.Standard.A1.Flex in availability domain...`

OCI currently documents **`1,500 OCPU-hours` and `9,000 GB-hours` per month** for Free Tier, equivalent to **`2 OCPUs` and `12 GB RAM`** running 24/7. The paid tenancy allowance is **`3,000 OCPU-hours` and `18,000 GB-hours` per month**, enough for **`4 OCPUs` and `24 GB RAM`** running 24/7. Either tenancy can hit a host-capacity error. [OCI Always Free resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm#compute) · [OCI price list](https://www.oracle.com/cloud/price-list/#compute)

> **PAYG Bypass (Zero Polling):** Want **4 OCPUs, 24 GB RAM, and 100 GB disk** without a polling script? Set the root tenancy quotas first, then follow [Upgrading Oracle Cloud Always Free ARM64 from 2 OCPU / 12 GB to 4 OCPU / 24 GB at $0/Month](/posts/upgrade-oracle-always-free-arm-4-ocpu-24gb-payg-zero-cost/). Launch and resize timing depend on host availability.

Clicking "Create" manually in the web console is an exercise in futility. In this post, I will share the exact automated strategy and Python script we used to reliably capture our **`arm10`** powerhouse instance.

---

## 🎯 The Strategy: Why Manual Creation Fails

Cloud capacity fluctuates dynamically. When other users terminate test instances, decommission pods, or resize workloads, capacity becomes available for mere seconds before being claimed.

To catch these capacity windows, you need an automated process that:
1. **Polls OCI Compute APIs continuously** in a loop.
2. **Handles rate limits and API backoff** gracefully.
3. **Pre-provisions all networking, cloud-init scripts, and SSH keys** so the instance immediately boots into a ready state the instant capacity appears.

---

## 🛠️ The Automated Python Provisioner Script

Here is the clean, production-ready Python script using the official `oci` Python SDK:

```python
#!/usr/bin/env python3
"""
Oracle Cloud Infrastructure (OCI) ARM64 Ampere A1 Automated Provisioner
Continuously attempts to create an A1.Flex compute instance until capacity is secured.
"""

import time
import sys
import oci

# ==============================================================================
# Configuration Parameters (Replace with your compartment and subnet OCIDs)
# ==============================================================================
COMPARTMENT_ID = "ocid1.compartment.oc1..example_compartment_ocid"
SUBNET_ID      = "ocid1.subnet.oc1..example_subnet_ocid"
IMAGE_ID       = "ocid1.image.oc1..example_oracle_linux_arm64_image_ocid"
SSH_PUBLIC_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI... user@workstation"

INSTANCE_NAME  = "arm10"
OCPUS          = 2       # CPU requested to fit a smaller host slot
MEMORY_IN_GBS  = 12      # RAM requested to fit the same host slot
BOOT_VOLUME_GB = 50      # Boot volume size in GB

def create_instance_client():
    # Load configuration from ~/.oci/config
    config = oci.config.from_file()
    return oci.core.ComputeClient(config), config

def launch_arm_instance():
    compute_client, config = create_instance_client()
    
    # 1. Discover Availability Domain
    identity_client = oci.identity.IdentityClient(config)
    ads = identity_client.list_availability_domains(COMPARTMENT_ID).data
    target_ad = ads[0].name
    print(f"🎯 Target Availability Domain: {target_ad}")

    # 2. Build Instance Launch Details
    launch_details = oci.core.models.LaunchInstanceDetails(
        compartment_id=COMPARTMENT_ID,
        availability_domain=target_ad,
        display_name=INSTANCE_NAME,
        shape="VM.Standard.A1.Flex",
        shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(
            ocpus=OCPUS,
            memory_in_gbs=MEMORY_IN_GBS
        ),
        source_details=oci.core.models.InstanceSourceViaImageDetails(
            image_id=IMAGE_ID,
            boot_volume_size_in_gbs=BOOT_VOLUME_GB
        ),
        create_vnic_details=oci.core.models.CreateVnicDetails(
            subnet_id=SUBNET_ID,
            assign_public_ip=False  # Routed internally via our Gateway node
        ),
        metadata={
            "ssh_authorized_keys": SSH_PUBLIC_KEY
        }
    )

    # 3. Continuous Provisioning Loop
    attempt = 1
    delay_seconds = 30  # Polling interval

    print(f"🚀 Starting automated provisioning for {INSTANCE_NAME} ({OCPUS} OCPU / {MEMORY_IN_GBS}GB RAM)...")

    while True:
        try:
            print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Attempt #{attempt}: Requesting VM.Standard.A1.Flex...")
            response = compute_client.launch_instance(launch_details)
            instance_id = response.data.id
            print(f"\n🎉 SUCCESS! Instance provisioned successfully!")
            print(f"📋 Instance OCID: {instance_id}")
            break

        except oci.exceptions.ServiceError as e:
            if e.status == 500 and "Out of host capacity" in e.message:
                print(f"   ⏳ Capacity full. Retrying in {delay_seconds}s...")
            elif e.status == 429:
                print(f"   ⚠️ Rate limited (HTTP 429). Backing off for 60s...")
                time.sleep(30)
            else:
                print(f"   ❌ Unexpected Error [{e.status}]: {e.message}")
            
            time.sleep(delay_seconds)
            attempt += 1

if __name__ == "__main__":
    launch_arm_instance()
```

---

## 💡 4 Essential Tips for Maximum Success

### 1. Start With a Smaller A1 Shape
* The script requests **2 OCPUs and 12 GB RAM** to fit smaller openings on saturated A1 hosts. A smaller shape can launch sooner because it needs fewer cores and less memory free on the same host. If this request still fails, try an even smaller shape.
* Check your tenancy's remaining A1 allowance before launching. You can resize later when capacity is available and your tenancy's limits and quotas allow it.

### 2. Run the Script on an Existing Free Micro Instance
* Instead of running the script on your local laptop (which goes to sleep when closed), run the provisioning script in a `tmux` or `systemd` background session on an existing **AMD64 E2.1.Micro (`amd10`)** instance within the same Oracle Cloud region.
* This ensures 24/7 uninterrupted execution with **0ms regional network latency** to OCI API endpoints!

### 3. Sizing Your Boot Volume
* Oracle Cloud gives you **200 GB of free total boot volume storage**.
* Allocate 50 GB to each of your two AMD instances and 50–100 GB to your ARM instance to stay comfortably within the 200 GB limit.

### 4. Keep VNIC Private if Using an Ingress Gateway
* If you run a dedicated edge gateway (like our `amd10` running Caddy), set `assign_public_ip=False` on the ARM instance. 
* This saves your 1 free public IPv4 address for your edge gateway and routes internal traffic securely across the Oracle VCN private subnet (`10.0.0.0/16`).

---

## 🏆 The Result: Our `arm10` Powerhouse is Live!

Using this exact method, our script caught a capacity window and successfully spun up **`arm10`**:
* **Architecture**: `aarch64` Ampere Altra
* **Specs**: 2 OCPUs / 12 GB RAM / 50 GB NVMe Storage
* **Role**: K3s Kubernetes Control Plane, PostgreSQL 18.6 with `pgvector`, AnythingLLM Document RAG, and Memos AI Journal.

With a little patience and automation, you can unlock enterprise-grade cloud compute completely for free! 🚀☁️

## Frequently Asked Questions

### Why does Oracle Cloud say 'Out of host capacity' for VM.Standard.A1.Flex?

OCI has no available A1 host capacity for the requested shape in that availability domain. Try another availability domain in your home region, request a smaller shape, or retry after a delay.

### Does upgrading an Oracle Cloud account to PAYG fix 'Out of host capacity' at $0/month?

PAYG can give you access to a larger capacity pool, and A1 usage within the paid tenancy's free allowance costs $0. Host availability still varies. Set root compartment quotas and check your tenancy's allowance before resizing.

### What polling interval avoids HTTP 429 rate limits when auto-provisioning OCI Ampere A1?

Start with 30 seconds between capacity retries. This script waits 60 seconds after HTTP 429. Increase the delay if throttling persists and honor Retry-After when OCI provides it.

> **Oracle Cloud Always Free `$0` Production Series**
>
> 1. [Build a production cloud on an AMD Micro VM](/posts/building-my-always-free-cloud/)
> 2. [Provision an ARM64 Ampere A1 instance](/posts/snagging-oracle-always-free-arm-ampere/) (this post)
> 3. [Resize Ampere A1 on quota-locked PAYG](/posts/upgrade-oracle-always-free-arm-4-ocpu-24gb-payg-zero-cost/)
> 4. [Build a hybrid K3s fleet](/posts/hybrid-k3s-kubernetes-architecture-2026/)
