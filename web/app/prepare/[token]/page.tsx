import type { Metadata } from "next";
import PrepareFromLink from "./PrepareFromLink";

// The address is the key to somebody's details: keep it out of search engines, and out
// of the "where did you come from" header when a link on the page is followed.
export const metadata: Metadata = {
  title: "Get ready for your visit",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default async function PreparePage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  return <PrepareFromLink token={token} />;
}
