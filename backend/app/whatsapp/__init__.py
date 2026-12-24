"""The WhatsApp channel. The chat brain in app/agents is the same as for the website.

incoming.py  reads what Meta sends
inbox.py     saves each message id once and runs the chat brain
format.py    turns a reply into WhatsApp messages within Meta's limits
outbox.py    sends saved messages and keeps their delivery status
client.py    calls Meta's API
runtime.py   connects these parts in the running server
"""
