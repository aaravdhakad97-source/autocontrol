"""The Master Engine: classify -> route -> execute (with failover) -> verify -> bill.

Request flow (see pipeline.py):

    Guard (route)  : session, rate limits, moderation, credit reservation
    Classifier     : intent (chat, website_build, code, ...) + difficulty (easy/medium/hard)
    Router         : score = quality_fit*w_q + reliability*w_r + speed*w_s + cost_efficiency*w_c
    Strategy       : single | fusion (team mode) | pipeline (website build) | website_edit | compare | image
    Executor       : streams from the chosen model, fails over across keys/models/providers
    Verifier       : a second model double-checks hard answers
    Billing        : settle the reservation to real cost x margin, write ledger + logs
Every step emits Server-Sent Events that drive the chat UI and the robot animations.
"""
