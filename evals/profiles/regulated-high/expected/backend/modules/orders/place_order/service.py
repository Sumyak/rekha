"""Place order: the use case, and the feature's entry point.

Load data, call `logic`, save, call adapters. The ORM is allowed here. A flow across modules lives in this
feature's `workflow.py` (`make new-workflow`), and this file calls it.
"""
