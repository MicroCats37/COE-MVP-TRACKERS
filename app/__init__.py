"""The temporary COE service.

The package holds the FastAPI application that serves the COE tracker UI
while the generic Nest platform is still in progress. It is a **standalone**
service: it owns its own storage and it never mutates the data of the Nest
backend.
"""

__version__ = "0.1.0"
