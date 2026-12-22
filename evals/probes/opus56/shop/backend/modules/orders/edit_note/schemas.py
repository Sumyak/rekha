"""Edit note: the shapes of requests and answers.

They become the generated frontend client.
"""

from ninja import Schema


class NoteIn(Schema):
    note: str


class NoteOut(Schema):
    note: str
