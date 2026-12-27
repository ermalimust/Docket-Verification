------------------------- MODULE DocketRounds --------------------------
EXTENDS Integers, FiniteSets, TLC

\* One height, a fixed predecessor, four equal voters and q=3.
\* Voters 1..3 follow the rules. The fourth can complete any pair,
\* equivocate or withhold. There are two distinct full IDs for possible
\* fresh values per turn, each bound to its creation turn and author.
\* A valid designated signature is a premise of accepting an envelope.
\* Neither a timeout signature nor a cryptographic primitive is modeled.
CONSTANTS Last, Mode, Restore
ASSUME /\ Last \in 1..4
       /\ Mode \in {"Explore", "Progress", "WithGuard", "GuardOff"}
       /\ Restore \in BOOLEAN
       /\ (Mode \in {"WithGuard", "GuardOff"} => Last = 4)

H == 1..3
None == -1
Nil == 0
Values == 1..(2*(Last+1))
Fresh(t) == {2*t+1, 2*t+2}
Born(b) == (b-1) \div 2
Zero == [block |-> Nil, at |-> None, vote |-> Nil]
Off  == [block |-> None, at |-> None, vote |-> None]
Empty == [v \in H |-> Zero]
ZeroVotes == [v \in H |-> None]
NoQ == [b \in {Nil} \cup Values |-> None]

VARIABLES r, phase, mem, disk, down, pv, pol, origin, possible, offer
vars == <<r,phase,mem,disk,down,pv,pol,origin,possible,offer>>

Init ==
    /\ r = 0 /\ phase = "start"
    /\ mem = Empty /\ disk = Empty /\ down = {}
    /\ pv = ZeroVotes /\ pol = NoQ
    /\ origin = {} /\ possible = {} /\ offer = None

\* Only a higher conflicting prevote quorum may release a lock between
\* rounds. A quorum for nil is also allowed to do this.
MayUnlock(v) ==
    /\ mem[v].block # Nil
    /\ \E b \in {Nil} \cup Values :
          b # mem[v].block /\ pol[b] > mem[v].at /\ pol[b] < r
Unlock ==
    /\ phase = "start"
    /\ \E v \in H : /\ MayUnlock(v)
                     /\ mem' = [mem EXCEPT ![v] = Zero]
    /\ UNCHANGED <<r,phase,disk,down,pv,pol,origin,possible,offer>>

\* Missing and nil prevotes are different. For relay, an earlier quorum
\* for this exact block must be available, including its creation round.
Relay(b) == Born(b) <= pol[b] /\ pol[b] < r
Owner(t) == ((t+3) % 4) + 1
FreshAllowed(b,t) == Owner(Born(b)) = Owner(t)
                     /\ (Mode = "GuardOff" \/ Born(b) = t)
Unlocked == {b \in Values: FreshAllowed(b,r) \/ Relay(b)}
Choices(v) == IF mem[v].block # Nil THEN {None,mem[v].block}
              ELSE {None,Nil} \cup Unlocked
Vectors(A,B,C) == {<<x,y,z>> : x \in A, y \in B, z \in C}
Ordinary ==
    /\ phase = "start"
    /\ (Mode = "Explore" \/ (Mode = "Progress" /\ r < Last))
    /\ pv' \in Vectors(Choices(1), Choices(2), Choices(3))
    /\ Cardinality({i \in H: pv'[i] # None}) >= 2
    /\ phase' = "polka"
    /\ UNCHANGED <<r,mem,disk,down,pol,origin,possible,offer>>

\* A controlled regression uses a repeated designated author. A block is
\* offered fresh at the next cycle with a label of turn 0. Until then
\* every honest voter prevoted nil. The test switch changes just the
\* equality check, not the relaying rule or any signing assumption.
DelayedEnvelope ==
    /\ Mode \in {"WithGuard","GuardOff"} /\ phase = "start"
    /\ pv' = [v \in H |-> IF r = 4 /\ FreshAllowed(1,r) THEN 1 ELSE Nil]
    /\ phase' = "polka"
    /\ UNCHANGED <<r,mem,disk,down,pol,origin,possible,offer>>

\* Progress variant only. At or before Last, one common, valid, timely
\* proposal reaches the honest voters. Its proof, if needed, releases
\* lower incompatible locks BEFORE prevote. No vote is forced here.
Ready(b) ==
    /\ b \in Unlocked
    /\ \A v \in H :
        \/ mem[v].block \in {Nil,b}
        \/ (Relay(b) /\ pol[b] > mem[v].at)
Align ==
    /\ Mode = "Progress" /\ phase = "start"
    /\ \E b \in Values :
        /\ Ready(b)
        /\ offer' = b
        /\ mem' = [v \in H |-> IF mem[v].block \in {Nil,b}
                                THEN mem[v] ELSE Zero]
    /\ phase' = "aligned"
    /\ UNCHANGED <<r,disk,down,pv,pol,origin,possible>>
VoteFor(b,v) == IF mem[v].block # Nil THEN mem[v].block
                ELSE IF b \in Unlocked THEN b ELSE Nil
TimelyVotes ==
    /\ phase = "aligned"
    /\ pv' = [v \in H |-> VoteFor(offer,v)] /\ phase' = "polka"
    /\ UNCHANGED <<r,mem,disk,down,pol,origin,possible,offer>>

\* Two equal non-missing honest prevotes could be supplemented by
\* Byzantine voter 4. With three honest votes no help is required.
Pair(v) == IF v[1] = v[2] \/ v[1] = v[3] THEN v[1]
           ELSE IF v[2] = v[3] THEN v[2] ELSE None
Shared(v) == v[1] = v[2] /\ v[2] = v[3]
Evidence ==
    IF Shared(pv) THEN {pv[1]} ELSE {None,Pair(pv)}
\* Delivery status per voter: keep the old lock if no proof was seen,
\* clear if nil or a different value was proved but bytes are missing,
\* or accept a complete block and sign its non-nil precommit. "vote=0"
\* groups a nil precommit and no non-nil precommit. The positive votes
\* remain distinct full IDs. The durable cut is after signing, pre-send.
ChoicesPC(v,q) ==
    LET keep == [mem[v] EXCEPT !.vote = Nil]
        take == [block |-> q, at |-> r, vote |-> q]
    IN IF offer # None THEN IF q \in Values THEN {take} ELSE {Zero}
       ELSE IF q = None THEN {keep}
       ELSE IF q = Nil THEN {keep,Zero}
       ELSE IF q = mem[v].block THEN {keep,take}
       ELSE {keep,Zero,take}
Precommit ==
    /\ phase = "polka"
    /\ \E q \in Evidence :
        /\ pol' = IF q = None THEN pol ELSE [pol EXCEPT ![q] = r]
        /\ origin' = IF q \in Fresh(r) /\ (\E v \in H : pv[v] = q)
                     THEN origin \cup {q} ELSE origin
        /\ mem' \in Vectors(ChoicesPC(1,q), ChoicesPC(2,q), ChoicesPC(3,q))
    /\ disk' = mem' /\ pv' = ZeroVotes /\ phase' = "sealed"
    /\ UNCHANGED <<r,down,possible,offer>>

\* A single honest process or all three can stop after a durable write.
\* A timely round excludes further outages. Recovery is a premise being
\* exercised, not a proof that a real WAL implements it.
Crash ==
    /\ phase = "sealed" /\ offer = None /\ Mode \in {"Explore","Progress"}
    /\ down' \in {{1},{2},{3},H}
    /\ mem' = [v \in H |-> IF v \in down' THEN Off ELSE mem[v]]
    /\ phase' = "out"
    /\ UNCHANGED <<r,disk,pv,pol,origin,possible,offer>>
Recover ==
    /\ phase = "out"
    /\ mem' = [v \in H |-> IF v \notin down THEN mem[v]
                           ELSE IF Restore THEN disk[v] ELSE Zero]
    /\ down' = {} /\ phase' = "resumed"
    /\ UNCHANGED <<r,disk,pv,pol,origin,possible,offer>>

\* Retain every possible decision, even if only one process learned
\* it. Continue the conservative search through later rounds. Completing
\* the progress experiment demands three matching honest precommits.
Send ==
    /\ phase \in {"sealed","resumed"}
    /\ LET s == [v \in H |-> mem[v].vote]
           b == Pair(s)
           done == offer # None /\ Shared(s) /\ b \in Values
       IN /\ possible' = IF b \in Values THEN possible \cup {b} ELSE possible
          /\ phase' = IF done THEN "decided"
                      ELSE IF r = Last THEN "end" ELSE "start"
          /\ r' = IF done \/ r = Last THEN r ELSE r+1
    /\ offer' = None /\ disk' = Empty
    /\ mem' = [v \in H |-> [mem[v] EXCEPT !.vote = Nil]]
    /\ UNCHANGED <<down,pv,pol,origin>>

Next == Unlock \/ Ordinary \/ DelayedEnvelope \/ Align \/ TimelyVotes \/ Precommit \/
        Crash \/ Recover \/ Send \/ (phase \in {"decided","end"} /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars
FairSpec == Spec /\ WF_vars(Next)

CutPreserved == phase # "resumed" \/ mem = disk
At(v) == IF v \in down THEN disk[v] ELSE mem[v]
Shape ==
    /\ (phase = "out") = (down # {})
    /\ \A v \in H :
        /\ ((v \in down) = (mem[v] = Off))
        /\ At(v).block \in {Nil} \cup Values
        /\ At(v).vote \in {Nil,At(v).block}
        /\ ((At(v).at = None) = (At(v).block = Nil))
        /\ At(v).at <= r
OriginBound ==
    /\ possible \subseteq origin
    /\ \A b \in Values : pol[b] >= 0 => b \in origin /\ Born(b) <= pol[b]
    /\ \A v \in H : At(v).block # Nil =>
        /\ At(v).block \in origin
        /\ Born(At(v).block) <= At(v).at
        /\ At(v).at <= pol[At(v).block]
        /\ At(v).vote \in {Nil,At(v).block}
Witnessed == possible \subseteq origin
Agreement == Cardinality(possible) <= 1
Support == \A b \in possible: Cardinality({v \in H: At(v).block = b}) >= 2
SomeCompatibleValue == phase # "start" \/ (\E b \in Values: Ready(b))
Progress == <> (phase = "decided")
=============================================================================
