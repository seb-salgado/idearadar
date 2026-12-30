# Opportunity Rubric (0–4)

## What this is for

This rubric answers one question about a finding: **"Is this worth the user's attention as something a new product could win?"**

The unit we extract stays the **unmet need** (need / description / evidence_quotes / review_indices). This rubric **judges and ranks** that need as an **opportunity**.

Three things use it, so they all agree on what "good" means:

| Who | When | How |
|---|---|---|
| **The user** | Rating findings in the app | Picks a score 0–4. 👍 means 3 or 4. |
| **LLM judge** | Eval 4 | Fills in the signal checklist, then scores. It is trusted only once it agrees with the user's ratings. |
| **Analyzer prompt** | Every run | Uses the signals to write findings that surface opportunity evidence. |

## Step 1: Gate (fail = score 0)

The finding scores **0** if **any** of these is true. Check them against the full text of the cited reviews, not just the quotes.

1. **Not supported.** The cited reviews don't say what the finding claims, or the quotes aren't really in them.
2. **Bug, outage, or broken core feature.** "Won't load", "scan is inaccurate", "logs me out". The incumbent's job is to fix these. A new product that "does the same thing but works" is not an opportunity by itself.
3. **Pricing or billing complaint.** "Too expensive", "surprise charge", "can't cancel", "lock this behind a paywall". Always 0, whatever the reason: a complaint that something costs money is never an opportunity. Distrust of the app's ratings or advice is not a pricing complaint, even when users suspect money is behind it.
4. **Content moderation, policy, or support issue.** "Bad content in the feed", "support never answers".
5. **Too vague to build.** You can't say in one sentence what the product would do.

## Step 2: Signal checklist

For each signal, write **present / absent**, and if it's present, cite the evidence (a quote plus its review number). **No evidence means absent.** Don't infer a signal from how plausible it sounds.

### ★ Hard for the incumbent to fix (the key signal)

This is what separates an *opportunity* from a *feature request*. It's present only if at least one of these tests holds:

| Test | Question | Example |
|---|---|---|
| **Business-model conflict** | Would fixing it hurt how the incumbent makes money (ads, selling data, paid placements, paywalls)? | Users suspect Yuka takes payment for better scores. Yuka can't credibly fix trust in its own scores. |
| **Different data or operations** | Does it need a data asset or operation the incumbent doesn't have (lab testing, supply-chain data, human experts, hardware)? | Real lab-test results for supplement brands, not ingredient-based guesses. |
| **Crosses apps or platforms** | Does it need data from competitors or other platforms the incumbent won't integrate with? | One tracker that combines stacks from three supplement apps. |
| **Structurally different user** | Is it a whole product for a user the incumbent isn't built for (caregivers, coaches, clinicians), not just a toggle for current users? | A clinician managing twenty patients' supplement regimens. |

**Not hard to fix:** a missing setting, a missing feature on the app's own roadmap, database coverage gaps, UX friction, integrations the app could simply add.

### Demand signals

| Signal | Present when a review shows… | Doesn't count |
|---|---|---|
| **Workaround** | The user is doing extra work to get around the gap ("I export to a spreadsheet", "I google every product", "I use a second app for this"). | Just wishing it existed. |
| **Pay or switch** | Willingness to pay, having already switched, or actively looking ("I'd pay for", "switched from X", "looking for an alternative", "cancelled because"). | Wanting something *free* or *cheaper*. That's price sensitivity, not demand. |
| **Intensity** | It's frequent or it blocks something that matters: daily use, health or safety risk, "useless without this", strong emotion. | A mild "would be nice". |
| **Recurrence** | Two or more reviews describe it independently. Across two or more apps is stronger (the whole category is failing). | One review, however well written. |

### Counter-evidence (lowers the score by 1, not below 1)

- A review names a competitor that **already solves it** ("celiapp does that for free").
- The evidence shows the users **won't pay** ("every feature is already on my phone").

### Market (tie-breaker only)

Is this a category where iOS users already pay (health, fitness, finance, productivity)? Use it only to choose between two adjacent scores. **Never state user counts or market sizes.**

## Step 3: Score

| Score | Label | Rule |
|---|---|---|
| **0** | Not a finding | Fails the gate. |
| **1** | Feature request | Real need, but the incumbent could ship it, and demand signals are weak or missing. *"Tell the developer, not the user."* |
| **2** | Weak opportunity | **Either** hard to fix but thin evidence (one review, no demand signal), **or** strong demand (two or more demand signals) but the incumbent could fix it. |
| **3** | Opportunity | Hard to fix **and** at least one of workaround / pay-or-switch / intensity, **and** recurrence (two or more reviews). |
| **4** | Strong opportunity | Everything in 3, **plus** at least two *different* demand signals with their own evidence, **or** recurrence across two or more apps. |

Then apply counter-evidence. **👍 = 3 or 4.**

Expect most findings to land at 0–2. That's fine: this is a funnel. What matters is that the few 3s and 4s are real.

---

## Calibration anchors

These are real findings, scored with this rubric and approved by the user.

| App · need | Score | Why |
|---|---|---|
| AccuWeather · *reliable app launch during severe weather* | **0** | Outage (gate 2). "Stupid app wouldn't load" is a bug report. |
| Prove It · *reliable authentication and session persistence* | **0** | Bug (gate 2). |
| Cronometer · *flexible custom serving size entry* | **1** | Real daily friction, but it's a settings fix on Cronometer's roadmap. No sign it's hard to fix. |
| SuppCo · *managing supplement profiles for dependents* | **1** | Multiple profiles is an easy feature to add. One review. It would become a 2–3 if the evidence showed a *structurally different user* (e.g. professional caregivers) rather than "add a profile". |
| Cal AI · *third-party fitness tracker integration* | **2** | Strong demand (intensity: "useless to any people who train seriously", recurrence: 3 reviews), but Cal AI can just add Garmin/Fitbit sync. Fixable → capped at 2. |
| Fig · *cross-contamination data beyond label reading* | **2** | Hard to fix (different data: supply-chain info isn't on labels), plus intensity ("your app is useless", celiac). That makes a 3, but counter-evidence brings it to 2: "celiapp will do that for you for free". |
| I Am Sober · *privacy-respecting sobriety tracking without subscriptions* | **0** | The demand is to use it without a subscription: a complaint that something costs money, so gate 3. |
| Yuka · *transparent and consistent scoring methodology* | **3** | Business-model conflict: users suspect paid scores, and Yuka can't credibly audit itself. Intensity: trust in the core output is broken. Recurrence: 3 reviews with separate examples. |
| Prove It · *third-party lab testing results* | **3** | Different data/operations: real lab testing vs. ingredient inference. Intensity: "laced with mercury, would not know". Recurrence: 3 reviews. Not a 4: only one kind of demand signal, and it's in only one app. |

**Hypothetical 4** (no real finding reaches it yet): *"Supplement stack tracker that works across brands and apps"*. In reviews for three different supplement apps, users say they keep their full stack in a spreadsheet (workaround) because each app only knows its own catalog (crosses apps), and two say they'd pay for one place that checks interactions across everything (pay).

---

## LLM judge output (for Eval 4)

The judge gets the finding plus the **full text of every cited review**. It fills in the signals **before** it scores. Writing down the evidence first makes scores more consistent between runs, and when the judge disagrees with the user, it shows which signal it got wrong.

```json
{
  "gate": {"pass": true, "failed_rule": null},
  "signals": {
    "hard_to_fix":   {"present": true,  "test": "business_model | data_ops | cross_app | different_user | null", "evidence": "[3] \"...\""},
    "workaround":    {"present": false, "evidence": null},
    "pay_or_switch": {"present": false, "evidence": null},
    "intensity":     {"present": true,  "evidence": "[7] \"...\""},
    "recurrence":    {"reviews": 3, "apps": 1}
  },
  "counter_evidence": [],
  "score": 3,
  "rationale": "One sentence naming the signal that decided the score."
}
```

Judge rules: cite only evidence that's actually in the reviews. Don't reward a finding for being well written. When unsure between two scores, pick the lower one.
