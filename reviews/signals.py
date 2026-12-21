"""
Signals other modules can listen to (sent after the database commit, so a
receiver always sees the final state).

    review_finished(request, outcome)         outcome: approved | rejected | cancelled
    changes_requested(request, by, comment)   a reviewer sent it back for changes
"""

from django.dispatch import Signal

review_finished = Signal()
changes_requested = Signal()
