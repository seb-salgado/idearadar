import { notFound } from "next/navigation"
import { placeOf } from "@/lib/place"
import Home from "./home"

/** Every address of the app (lib/place.ts) is this one page, so going from one
 *  to another keeps what's on screen. */
export default async function Page({ params }: { params: Promise<{ path?: string[] }> }) {
  if (!placeOf(`/${((await params).path ?? []).join("/")}`)) notFound()
  return <Home />
}
