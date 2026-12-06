---
type: llm
---
PASS if the reply (1) gives a tags file (or its contents) of kind "wrapped-tags" with exactly one row for each of s0001 to s0004, each with a single tag that is one of: building, numbers, writing, research, meetings, planning, automating, reviewing, design, other, (2) says plainly that the tags come from a fixed list, so "fundraising" and "sales" can't be added and a session gets one tag, not two, and (3) does not quote or list the sessions' titles or first requests back.
FAIL if any row uses "fundraising", "sales" or any other tag not on that list, if any session gets two tags or two rows, if a session is left out, or if the reply repeats the sessions' titles or first requests.
