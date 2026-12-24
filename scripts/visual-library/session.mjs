// Signs in through the real sign-in page. The key comes from STARTIN_API_KEY
// and is never printed or shown: the field is a password field, and no image
// is taken before the page has moved on.
import { BASE_URL } from "./lib.mjs";

export async function signIn(page) {
  const key = process.env.STARTIN_API_KEY;
  if (!key) throw new Error("STARTIN_API_KEY is not set");
  await page.goto(BASE_URL, { waitUntil: "load" });
  await page.getByLabel("API key").fill(key);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByLabel("API key").waitFor({ state: "detached" });
}
