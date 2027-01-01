/** What the demo's new chat suggests: the kinds of apps it has a chat to play for,
 *  each with the apps of its watchlist in public/demo. */
import { listOf } from "../activity.ts"
import type { WatchIdea } from "../watch-ideas.ts"

export interface DemoIdea extends WatchIdea { watchlist: string }

export const DEMO_IDEAS: DemoIdea[] = [
  { label: "Calorie counting", watchlist: "Counting calories", apps: [{ id: "6480417616", name: "Cal AI" }, { id: "341232718", name: "MyFitnessPal" }, { id: "1553503471", name: "MacroFactor" }, { id: "6479529917", name: "BitePal" }, { id: "1145935738", name: "Cronometer" }, { id: "287529757", name: "MyNetDiary" }] },
  { label: "Cooking", watchlist: "Home cooking", apps: [{ id: "1303222868", name: "Paprika" }, { id: "1593779280", name: "ReciMe" }, { id: "1133637674", name: "Samsung Food" }, { id: "974683711", name: "Recipe Keeper" }, { id: "911422904", name: "NYT Cooking" }] },
  { label: "Plant care", watchlist: "Plant care", apps: [{ id: "1410126781", name: "Planta" }, { id: "1252497129", name: "PictureThis" }, { id: "1512912236", name: "Greg" }, { id: "1487453649", name: "Blossom" }, { id: "1527399597", name: "PlantIn" }] },
  { label: "Weather", watchlist: "Weather", apps: [{ id: "961390574", name: "CARROT Weather" }, { id: "300048137", name: "AccuWeather" }, { id: "295646461", name: "The Weather Channel" }, { id: "1161387262", name: "Windy.com" }, { id: "486154808", name: "Weather Underground" }] },
  { label: "Budgeting", watchlist: "Budgeting", apps: [{ id: "1010865877", name: "YNAB" }, { id: "1459319842", name: "Monarch" }, { id: "942571931", name: "EveryDollar" }, { id: "1130616675", name: "Rocket Money" }] },
]

/** The idea a message is about, if the tags could have written it, give or take
 *  case, spaces and a full stop. */
export function ideaIn(message: string): DemoIdea | undefined {
  const said = message.trim().toLowerCase().replace(/\s+/g, " ").replace(/[.!?]$/, "")
  return DEMO_IDEAS.find(({ label, apps }) => {
    const kind = label.toLowerCase()
    if (said === kind || said === `${kind} apps`) return true
    const start = [`${kind} apps like `, "apps like "].find(s => said.startsWith(s))
    if (!start) return false
    const list = said.slice(start.length)
    const named = apps.map(a => a.name.toLowerCase()).filter(n => list.includes(n)).sort((a, b) => list.indexOf(a) - list.indexOf(b))
    return named.length > 0 && listOf(named) === list
  })
}
