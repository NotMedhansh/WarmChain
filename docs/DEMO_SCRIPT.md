# Demo video script (target 2:45, hard limit 3:00)

Rules that shape this: the video must be on YouTube (public or unlisted, viewable
signed out), must show the project using AWS on screen, and is one of five judging
criteria. There is no live demo, so this is the only time judges see it run.

Before recording: press **Reset demo**, type the admin token, zoom the browser so
the map and feed are both visible, close other tabs, have the AWS console open on
the DynamoDB table in a second tab. Record the deployed Amplify URL, not localhost.
About 370 spoken words at a calm pace. Rehearse twice with a timer.

| Time | On screen | Say |
|---|---|---|
| 0:00 to 0:15 | A plain title card: "alaav (अलाव)". Then the WarmChain map. | "An alaav is the small fire people in North India gather around on the street to get through a winter night. For someone sleeping outside, that fire and a donated blanket are the whole plan. I'm [name], and this is WarmChain." |
| 0:15 to 0:30 | Slow pan over the map: shelters with rings, the priority queue. | "Donations aren't scarce. They're badly routed. One shelter gets a third pile of sweaters while another has no blankets. That's a fulfilment problem, so I built a small fulfilment system for Gurgaon's night shelters, on AWS." |
| 0:30 to 0:55 | Donate tab. Upload a photo of a jacket. Tags appear. Correct one field. Confirm. | "A donor takes a photo. Amazon Bedrock suggests the type, size and condition. It's only a suggestion, so the donor confirms or fixes it. If Bedrock is unavailable, the form still works by hand." [If in mock mode, say instead: "In this recording tagging is simulated, and the app says so right here."] |
| 0:55 to 1:15 | Shelter needs tab. Post a need. Point at the score. | "Shelters post what they need. Each need gets a priority: how urgent the shelter says it is, plus how cold its area is forecast to get." |
| 1:15 to 1:55 | Control room. Point at Sector 14 showing 4 of 4 jackets and Badshahpur short. Select Badshahpur, press **Trigger simulated cold wave**. Hold on the map as the zone turns violet, rings change, feed shows two REALLOCATED lines. | "Here's the centrepiece. Six medium jackets, eight wanted. Sector 14 was more urgent, so it has four. Now I simulate a cold wave in Badshahpur: two degrees. Priorities change, and two jackets that haven't shipped are re-routed. The event went through EventBridge to a Lambda, and the map picked it up within two seconds. The cold wave is simulated and labelled. The reallocation is real." |
| 1:55 to 2:25 | Click the Integrity chip. Cut to terminal: the live 40-thread test passing, then the load test table. Cut to the DynamoDB console showing an item row with `status` and `need_id`. | "The rule that matters: two shelters must never get the same item. Every allocation is a DynamoDB transaction that re-checks the item is still free. Here, forty threads claim one item at once on the deployed stack: one wins, thirty-nine are rejected. In my load test, [say your measured numbers], and every integrity check passed." |
| 2:25 to 2:40 | Volunteer route tab. | "Finally, a volunteer gets a route: pickups first, then deliveries. Distances are straight-line for now." |
| 2:40 to 2:50 | Architecture diagram from the README. | "Lambda, API Gateway, DynamoDB, EventBridge, Bedrock, S3 and Amplify, all defined in one SAM template. The repo lists exactly what's simulated." |
| 2:50 to 2:55 | Map again. | "WarmChain. So the warm things reach the cold places first." |

Checklist before uploading:
- [ ] Under 3:00 (aim for 2:50).
- [ ] AWS is visibly on screen (console tab and the API URL), not just mentioned.
- [ ] Every simulated thing is said or shown as simulated.
- [ ] Every number spoken is one you measured.
- [ ] No access keys, tokens or account IDs visible. Blur the account ID in console shots.
- [ ] Opens in a signed-out browser window.
