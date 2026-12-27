# Additional local pressure check

We added this check at 2026-12-27T09:01:11.023553+00:00 after observing the four
32-second comparison groups at 512 requests/s. Every condition in
that comparison served all scheduled requests within two seconds.
The second, exploratory check asks where the local client or service
starts to fall behind the schedule. This is a single-host diagnostic
with no message gates. It cannot supply a regional capacity estimate.

The [order wrapper](pressure.py) has SHA-256 dd258907ef9afc3022b60861f864ce13f04b644797038dc556a035469cfdee03.
It uses the same platform builds and experiment driver. Two groups
each compare the opaque application on the stock engine, the validating
application on the stock engine, and the integrated Work engine.
Offers are 512, 1024, 2048 and 4096 claims/s for 24 seconds with
a common prefix and an independent directory per arm. The second
group reverses the first. Each repetition uses new keys and tasks.
The trial duration matches the earlier 24-second window only.
The old code and platform differ. Keep all attempts. Report observed
rates, scheduled and actual dispatches, the two-second fraction, and
any observations missing by the end of follow-up. Do not call a
dispatch shortfall a consensus capacity estimate.

Use Python 3.11 or newer with the project dependencies. To repeat the
check from the root, supply the directory of the matching host
binaries and a new output folder outside of synchronized storage.

~~~text
python -B period/pressure.py BUILD/windows-amd64 NEW_DIRECTORY
~~~
