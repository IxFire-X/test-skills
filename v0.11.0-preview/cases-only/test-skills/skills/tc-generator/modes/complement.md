# Complement mode — «дополни набор»

The person asked to add what the accepted set lacks. Every case of the file of ready cases is that set: the code puts it into your answer unchanged; repeat none, rewrite none. Unlike the ordinary mixed batch, write for any requirement of the batch — those that have cases too — but only a check no ready case makes: compare each requirement, word by word, with the headers of the ready cases that cite it (`creq`), and read the documents and code where a header leaves it open. Write nothing else: no new canonical requirement (cite the `creq` of the ready ones), no second wording of a check the set has, no case for what the document does not say. Nothing is missing — answer with no case; that is a good answer. Number new cases from `next_numbers`.

Look here first, as these are the checks usually missed:
- every operation that changes data — a separate call without a token (or with another user's), where the requirement or the code restricts it;
- after a cancel or delete — check the neighbouring object stayed as it was;
- a limit, a length or a format named by a requirement — the value on the other side of it;
- a `needs` row of the file (a canonical requirement without a case) — write its case, or ask the analyst in `analyst_questions`.
