// The screens of the library. A screen that the application does not have yet
// is not listed here; docs/screenshots.md lists it as pending.
export const SCREENS = [
  {
    name: "10-system-health",
    path: "/",
    ready: (page) => page.getByText("Healthy").waitFor(),
  },
];
