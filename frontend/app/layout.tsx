import type { Metadata } from "next"
import { Inter } from "next/font/google"
import { ThemeProvider } from "next-themes"
import { cookies } from "next/headers"
import { SizeProvider } from "@/lib/size-context"
import { SidebarProvider } from "@/components/ui/sidebar"
import { MotionProvider } from "@/components/motion-provider"
import "./globals.css"

// No `weight` specified, so next/font/google serves the variable font —
// what Fluid's weight animations need. `variable` is what actually defines
// --font-sans: globals.css previously declared `--font-sans: var(--font-sans)`,
// which is circular, so the token resolved empty and `html { @apply font-sans }`
// fell back to Times. Fluid's components read that token, so it must be real.
// The opsz axis lets a label get heavier without getting wider (Fluid's
// fontWeights tokens set both wght and opsz).
const inter = Inter({ subsets: ["latin"], axes: ["opsz"], variable: "--font-sans" })

export const metadata: Metadata = {
  title: "IdeaRadar",
  description: "App Store review scraper and opportunity finder",
}

export default async function RootLayout({
  children,
}: {
  children: React.ReactNode
}) {
  // SidebarProvider only *writes* the collapse cookie — it initialises from
  // defaultOpen and never reads it back. So the server has to read it here
  // and seed the provider, which is why this lives in the layout rather than
  // the page. Without it the sidebar silently reopens on every reload.
  // Must be the literal, not sidebar-core's SIDEBAR_COOKIE_NAME export: that
  // module is "use client", and a Server Component importing from a client
  // module gets every export replaced by a client-reference proxy — so the
  // constant arrives as a function and cookies().get() silently misses.
  const sidebarOpen = (await cookies()).get("sidebar_state")?.value !== "false"

  return (
    <html lang="en" className={inter.variable} suppressHydrationWarning>
      <body className={inter.className}>
        <MotionProvider>
          <ThemeProvider attribute="class" defaultTheme="system" enableSystem>
            <SizeProvider defaultSize="default">
              <SidebarProvider width="18rem" defaultOpen={sidebarOpen}>{children}</SidebarProvider>
            </SizeProvider>
          </ThemeProvider>
        </MotionProvider>
      </body>
    </html>
  )
}
