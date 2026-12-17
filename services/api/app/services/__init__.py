"""Service layer.

Modules are imported directly (`from app.services import sla_service`) rather
than re-exported here. Re-exporting would create import cycles, because the
ticket service depends on the SLA service and the classification service depends
on the ticket model.
"""
