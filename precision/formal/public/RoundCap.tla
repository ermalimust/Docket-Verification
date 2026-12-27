------------------------------ MODULE RoundCap -----------------------------
EXTENDS Naturals
\* Controlled liveness witness, not a claim that a deployed network hit
\* this state. In the finite asynchronous prefix, enough prevotes for nil
\* arrive before block data and all three honest precommits are nil.
\* Every certificate below the old limit is available. Stabilization is
\* after the last nil precommit, before that precommit-wait timer fires.
CONSTANTS Cap, Legacy
ASSUME /\ Cap = 128 /\ Legacy \in BOOLEAN
VARIABLES r, phase, sync, certificates
vars == <<r,phase,sync,certificates>>
Init == r = 0 /\ phase = "propose" /\ sync = FALSE /\ certificates = 0

NilPolka ==
    /\ phase = "propose" /\ ~sync /\ r <= Cap
    /\ phase' = "nil_polka"
    /\ UNCHANGED <<r,sync,certificates>>
NilPrecommits ==
    /\ phase = "nil_polka"
    /\ phase' = "wait" /\ sync' = (r = Cap)
    /\ UNCHANGED <<r,certificates>>
Expire ==
    /\ phase = "wait"
    /\ IF Legacy /\ r = Cap
       THEN /\ phase' = "exhausted" /\ UNCHANGED <<r,certificates>>
       ELSE /\ phase' = "propose" /\ r' = r + 1
            /\ certificates' = IF Legacy THEN certificates + 1 ELSE certificates
    /\ UNCHANGED sync
Responsive ==
    /\ sync /\ r = Cap+1 /\ phase \in {"propose","positive_polka"}
    /\ phase' = IF phase = "propose" THEN "positive_polka" ELSE "decided"
    /\ UNCHANGED <<r,sync,certificates>>
Next == NilPolka \/ NilPrecommits \/ Expire \/ Responsive
        \/ (phase \in {"exhausted","decided"} /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
Coverage == IF Legacy THEN certificates = r ELSE certificates = 0
ReachSync == <>sync
Progress == <> (phase = "decided")
=============================================================================
