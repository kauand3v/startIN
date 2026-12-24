import Link from "next/link";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <main className="mx-auto flex min-h-dvh max-w-lg flex-col items-start justify-center gap-4 p-6">
      <h1 className="text-2xl font-medium">There is nothing at this address</h1>
      <p className="text-ivory-soft">The page may have moved, or the link may be incomplete.</p>
      <Button asChild variant="ivory">
        <Link href="/">Go to the overview</Link>
      </Button>
    </main>
  );
}
