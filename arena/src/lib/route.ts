import { useEffect, useState } from "react";

// Hash routes, so the console works from any static host and any sub-path.
//   #/                  home, first workload
//   #/w/<workload>      home, with that workload's leaderboard open
//   #/result/<workload> the result for a workload
//   #/chip/<silicon>    one chip across every workload
export type Route =
  | { page: "home"; workload?: string }
  | { page: "result"; workload: string }
  | { page: "chip"; silicon: string }
  | { page: "contributors" }
  | { page: "customers" };

export function parse(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean).map(decodeURIComponent);
  if (parts[0] === "result" && parts[1]) return { page: "result", workload: parts[1] };
  if (parts[0] === "chip" && parts[1]) return { page: "chip", silicon: parts[1] };
  if (parts[0] === "contributors") return { page: "contributors" };
  if (parts[0] === "customers") return { page: "customers" };
  if (parts[0] === "w" && parts[1]) return { page: "home", workload: parts[1] };
  return { page: "home" };
}

export const href = {
  home: (workload?: string) => (workload ? `#/w/${workload}` : "#/"),
  result: (workload: string) => `#/result/${workload}`,
  chip: (silicon: string) => `#/chip/${silicon}`,
  contributors: "#/contributors",
  customers: "#/customers",
};

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parse(location.hash));
  useEffect(() => {
    const on = () => setRoute(parse(location.hash));
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  return route;
}
