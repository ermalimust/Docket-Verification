-------------------------- MODULE TwoHistories ------------------------------
EXTENDS Integers, FiniteSets
\* Product of two commit-level machines. Each side independently chooses
\* a signed submission and its charged creation round. There is no native
\* reconfiguration. A previously spent submission is filtered before the
\* committed candidate. A job can also be reissued under a new exact ID.
CONSTANT Test
ASSUME Test \in {"Clean","Coupled","Authors"}
V == 1..4
NoClaim == 0
Inputs == {NoClaim,1,2,3}
Job(x) == IF x = 3 THEN 2 ELSE 1
Subject(x) == IF x = 1 THEN 1 ELSE 2
Units(x) == IF x = 3 THEN 3 ELSE 2
E == 2
C == 3
B == 16
Rho == 16
Zeros == [i \in V |-> 0]
Plain == [i \in V |-> B]
Total(x) == x[1]+x[2]+x[3]+x[4]
Common == [epoch |-> 1, f |-> 1, lock |-> "native", commit |-> "native"]
Genesis ==
  [rules |-> Common,
   committee |-> [i \in V |-> [key |-> i, power |-> 1, priority |-> 0]],
   weights |-> Plain, earned |-> Zeros, exact |-> {}, used |-> {},
   accepted |-> 0, creator |-> 0]

\* Project native authority from the actual committee records. Proposer
\* priority is intentionally visible to selection but absent from Obs.
Power(s) == [i \in DOMAIN s.committee |-> s.committee[i].power]
Obs(s) ==
  [rules |-> s.rules, members |-> DOMAIN s.committee,
   keys |-> [i \in DOMAIN s.committee |-> s.committee[i].key],
   power |-> Power(s), threshold |-> 1 + ((2*Total(Power(s))) \div 3)]
Z(s) == [i \in V |-> s.committee[i].priority]
Turn(z,a,eligible) ==
  LET t == [i \in V |-> z[i]+a[i]]
      i == CHOOSE k \in eligible :
              \A j \in eligible :
                t[k] > t[j] \/ (t[k] = t[j] /\ k <= j)
  IN [who |-> i, after |-> [t EXCEPT ![i] = @-Total(a)]]
Pick(s,r) ==
  LET first == Turn(Z(s),s.weights,V)
  IN IF r = 0 THEN first ELSE Turn(first.after,s.weights,V \ {first.who})
Settle(u) ==
  LET den == IF Total(u) > C THEN Total(u) ELSE C
  IN [i \in V |-> B + ((Rho*C*u[i]) \div den)]

Commit(s,x,r,h) ==
  LET pick == Pick(s,r)
      ok == x # NoClaim /\ x \notin s.exact /\ Job(x) \notin s.used
      next == IF ok THEN [s.earned EXCEPT ![Subject(x)] = @+Units(x)] ELSE s.earned
      boundary == (h % E) = 0
      a == IF boundary THEN Settle(next) ELSE s.weights
      new == [i \in V |->
               [key |-> s.committee[i].key,
                power |-> IF Test = "Coupled" /\ boundary
                          THEN a[i] ELSE s.committee[i].power,
                priority |-> IF boundary THEN 0 ELSE pick.after[i]]]
  IN [rules |-> s.rules, committee |-> new,
      weights |-> a, earned |-> IF boundary THEN Zeros ELSE next,
      exact |-> IF ok THEN s.exact \cup {x} ELSE s.exact,
      used |-> IF ok THEN s.used \cup {Job(x)} ELSE s.used,
      accepted |-> s.accepted + (IF ok THEN 1 ELSE 0),
      creator |-> pick.who]

VARIABLES h, left, right
vars == <<h,left,right>>
Init == h = 0 /\ left = Genesis /\ right = Genesis
Rounds == IF Test = "Authors" THEN {0} ELSE {0,1}
Succ(s) == {Commit(s,x,r,h+1) : x \in Inputs, r \in Rounds}
Next ==
    \/ /\ h < 2*E
       /\ h' = h+1
       /\ left' \in Succ(left)
       /\ right' \in Succ(right)
    \/ /\ h = 2*E /\ UNCHANGED vars
Spec == Init /\ [][Next]_vars

EqualAuthority == Obs(left) = Obs(right)
NoDrift == Obs(left) = Obs(Genesis) /\ Obs(right) = Obs(Genesis)
Consistent(s) ==
    /\ s.accepted = Cardinality(s.exact)
    /\ s.accepted = Cardinality(s.used)
    /\ {Job(x): x \in s.exact} = s.used
    /\ Total(Z(s)) = 0
    /\ Total(s.weights) <= 4*B+Rho*C
    /\ \A i \in V : s.weights[i] >= B
    /\ ((h % E) = 0 => (s.earned = Zeros /\ Z(s) = Zeros))
Settlement == Consistent(left) /\ Consistent(right)
Keep(s,t) ==
    /\ s.exact \subseteq t.exact /\ s.used \subseteq t.used
    /\ s.accepted <= t.accepted
    /\ ((h+1) % E # 0 => s.weights = t.weights)
Preservation == [][Keep(left,left') /\ Keep(right,right')]_vars
SameAuthor == left.creator = right.creator
=============================================================================
