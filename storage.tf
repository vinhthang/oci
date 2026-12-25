# ==============================================================================
# Off-Host Disaster Recovery Storage — OCI Always Free Object Storage (ADR-0070)
# Standard tier includes 20 GB Always Free ($0/mo); 14-day lifecycle caps usage.
# ==============================================================================

data "oci_objectstorage_namespace" "ns" {
  compartment_id = local.compartment_id
}

resource "oci_objectstorage_bucket" "fleet_backups" {
  compartment_id = local.compartment_id
  namespace      = data.oci_objectstorage_namespace.ns.namespace
  name           = "vinhthang-fleet-backups"
  access_type    = "NoPublicAccess"
  storage_tier   = "Standard"
  versioning     = "Disabled"
  auto_tiering   = "Disabled"

  lifecycle {
    prevent_destroy = true
  }
}

resource "oci_identity_policy" "objectstorage_lifecycle" {
  compartment_id = var.tenancy_ocid
  name           = "objectstorage-lifecycle-policy"
  description    = "Allow OCI Object Storage service principal to execute bucket lifecycle rules (ADR-0070)"
  statements = [
    "Allow service objectstorage-${var.region} to manage object-family in tenancy",
  ]
}

resource "oci_objectstorage_object_lifecycle_policy" "fleet_backups_retention" {
  depends_on = [oci_identity_policy.objectstorage_lifecycle]
  namespace  = data.oci_objectstorage_namespace.ns.namespace
  bucket     = oci_objectstorage_bucket.fleet_backups.name

  rules {
    name        = "expire-backups-after-14-days"
    target      = "objects"
    action      = "DELETE"
    time_amount = 14
    time_unit   = "DAYS"
    is_enabled  = true
  }
}

resource "oci_objectstorage_preauthrequest" "fleet_backups_write_par" {
  namespace    = data.oci_objectstorage_namespace.ns.namespace
  bucket       = oci_objectstorage_bucket.fleet_backups.name
  name         = "fleet-nightly-backup-write-only"
  access_type  = "AnyObjectWrite"
  time_expires = var.backup_par_expiration
}
