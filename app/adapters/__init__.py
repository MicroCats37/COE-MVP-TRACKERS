"""The adapters of the storages.

An adapter is the only place that knows the language of a storage: the Flux
of InfluxDB, the SQL of the database. The rows and the records never leave the
adapter: what crosses the border is the value of the domain.
"""
