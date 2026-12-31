"""Compare article hashes against the manifest to detect added or updated articles.

Persist synchronization state only after a successful upload so failed articles
can be retried on the next run.
"""
