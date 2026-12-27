--------------------------- MODULE ChoiceGap ------------------------------
EXTENDS Naturals
\* Count only how many ready and other members remain in the current
\* permutation. The actual selector is one common deterministic order.
\* Allow every order and any nonempty suffix to over-approximate the gap.
VARIABLES n, d, ready, other, skipped, found
vars == <<n,d,ready,other,skipped,found>>

Init == /\ n \in {4,7,16}
        /\ d \in 1..n
        /\ ready \in 0..d
        /\ other \in 0..(n-d)
        /\ ready + other > 0
        /\ skipped = 0 /\ found = FALSE
Select ==
        /\ ~found /\ ready > 0
        /\ found' = TRUE
        /\ UNCHANGED <<n,d,ready,other,skipped>>
Advance ==
        /\ ~found /\ other > 0
        /\ skipped' = skipped + 1
        /\ IF ready+other = 1
           THEN /\ ready' = d /\ other' = n-d
           ELSE /\ ready' = ready /\ other' = other-1
        /\ UNCHANGED <<n,d,found>>
Next == Select \/ Advance \/ (found /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
Bound == skipped <= 2*(n-d)
EventuallyReady == <>found
=============================================================================
