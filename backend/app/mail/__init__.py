"""Account emails: invitations, reset codes, security notices (Week 13, D-070).

`queue()` adds one inside the caller's transaction; the worker's `deliver_queued()` sends it
(SMTP) or, when email is not set up, keeps it for the test mailbox. Templates: `templates.py`.
"""
