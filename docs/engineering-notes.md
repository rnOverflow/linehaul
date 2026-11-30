# Engineering notes: what went wrong and how it was found

Each of these was a real defect in this project's own code.

## Engine

**The Pareto front was boring.** The first version flew everything, so intercontinental routes cost
$128 to $132 while time swung 29 to 69 hours. A trade-off with one real axis is not a trade-off. Found by
printing the routes and reading them. Fix: a sea mode (slower, cheaper, much greener) between port hubs.
IDR to CVG now spans 28 h / $129 / 83 kg CO2 to 23 d / $13 / 3.5 kg.

**A parcel could depart for a closed hub.** If a parcel was created while its destination was closed, no
route existed, so the code planned as if the world were calm and then stamped that plan as already checked.
The re-validation step skipped it and it flew toward the closed hub. Found by
`test_nobody_is_routed_through_a_closed_hub`. Fix: such a plan is marked to be re-validated before its first
departure, so the parcel waits at its origin (`test_parcel_for_a_closed_destination_waits_then_delivers`).

**A plan reconstructed from events was ambiguous.** `fold` rebuilt the plan after a re-route by searching
for the hub, which breaks if a parcel ever revisits a hub. The event now records the plan index.

**Training data had survivorship bias.** Only parcels delivered before the run ended produced training rows,
so slow sea freight vanished and the late rate looked like 1 to 2%. Fix: stop new demand and let the network
drain before collecting.

**The model could not be loaded by the server.** Running `python -m linehaul.predict` pickled the class as
`__main__.RiskModel`, which no other process can import. Found the first time the model was loaded in a
fresh interpreter. Fix: the entry point re-imports through the package.

**Service codes collided.** Express and Economy both became "E" on the wire, so the map could not colour
them differently. Found while writing the front end.

## Front end

**Hubs stacked in the top-left corner.** A CSS animation on `transform` replaced the SVG `transform`
attribute that positioned each hub. Fix: position on an outer group, animate an inner one.

**A chart collapsed to 4 px.** A `height: auto` SVG in a CSS grid row is sized as its minimum, so the
trade-off chart was drawn behind the next card. Found by measuring boxes in the browser, not by guessing.
Fix: an aspect-ratio wrapper.

**The ticker went blank.** Exit animations never completed because messages arrived faster than they could
finish, so invisible old items pushed live ones off screen. Then the opposite problem: at 2x speed the
last three items changed every 200 ms and were always mid-fade. Fix: no exit animation, and routine
messages are rate-limited to one per 1.5 s while disruptions and re-routes always pass straight through.

**The page was wider than a phone.** The header's controls had a wide minimum width and the browser
zoomed out to fit. Fix: the header wraps to two rows at small sizes.
