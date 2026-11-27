"""The orchestration of the service.

The application layer is the only layer that knows the order of the work:
it asks the adapters for the data, it decides what the answer means and it
hands the answer to the presenters. It holds no transport and no query.
"""
