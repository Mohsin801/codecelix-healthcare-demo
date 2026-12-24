"""Voice calls through Vapi. Vapi only hears and speaks; every answer comes from our chat brain.

turns.py   one turn of the call: emergency check, repeated requests, then the chat graph
heard.py   turns spoken words into digits, times, days and choices, without an LLM
speech.py  turns a reply of the chat brain into words that sound right
vapi.py    keeps our two assistants at Vapi up to date (used by start-demo) and reads call costs
"""
