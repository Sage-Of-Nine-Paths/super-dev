# When the debate gets stuck

**Good suggestions** name one contract line, one way it fails, and the smallest change. Send back: "consider", "best practice", three things in one, a general worry without a path.

**Two experts each have a fact.** Write both as one sentence each: "If we do X, then ... for ...". Often they talk about different cases, and one small rule serves both.

| Clash | Usual way out |
|---|---|
| product wants speed, architect says too big | the middle way of the pitch: the one move that brings most of the gain. Write the number from which the big version is worth it. |
| simplicity wants less, security wants a check | the check stays, in one shared place |
| simplicity wants plain code, the repo has a pattern | the pattern of the repo, if two examples of the same role exist |
| database wants a rule, product says it blocks people | the sentence of the requirement decides. No sentence: no rule, or ask the user. |
| frontend wants one call, architect wants two | what is shown together and ready together comes together |
| extend a table or make a new one | both work: the user decides. Default is the linked new table, since it is easy to remove. |
| streamed answer, or checked before it is shown | checked, if a wrong answer does harm |

**Who is right is not a vote.** Three agents of the same model make the same mistake. A small run settles more than another round: try it, measure it, read the source.

**You rule with this order:** requirement and the user's words, then protection of people and data, then the way of the repo, then the smaller change, then taste.

**A question goes to the user** in this form. No names of experts, no words from the design:

> **Where should coupons be saved?**
> We already save discounts with each order, and three other screens read them.
> A. In the same place. One truth, but a mistake can hit those screens, and it is slow to undo.
> B. In an own place, linked to the order. Easy to remove. One more lookup. **My advice**, because coupons will also exist without an order.
> Changing this later: a few hours now, days once there is data.
