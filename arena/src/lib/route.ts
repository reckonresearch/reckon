import { useEffect, useState } from "react";

// Hash routes, so the console works from any static host and any sub-path.
//   #/                          home, first preset
//   #/w/<preset>?ttft=&tpot=    home, that preset's board, deadlines optional
//   #/w/custom?m=&p=&o=&b=&ttft=&tpot=
//   #/result/<preset|custom>?…&d=<commit>   a result; d pins the data it was made from
//   #/run                       the full workload form
//   #/chips  #/chip/<silicon>   the chip directory and one chip
//   #/records?chip=&model=&batch=&prompt=&output=
//   #/method  #/method/changes  #/contributors  #/customers
export type Params = Record<string, string>;

export type Route =
  | { page: "home"; workload?: string; params: Params }
  | { page: "result"; workload: string; params: Params }
  | { page: "run"; params: Params }
  | { page: "chips"; params: Params }
  | { page: "chip"; silicon: string; params: Params }
  | { page: "records"; params: Params }
  | { page: "method"; params: Params }
  | { page: "changes"; params: Params }
  | { page: "contributors"; params: Params }
  | { page: "customers"; params: Params };

export function parse(hash: string): Route {
  const raw = hash.replace(/^#\/?/, "");
  const q = raw.indexOf("?");
  const path = q < 0 ? raw : raw.slice(0, q);
  const params: Params = {};
  if (q >= 0) new URLSearchParams(raw.slice(q + 1)).forEach((v, k) => (params[k] = v));
  const parts = path.split("/").filter(Boolean).map((p) => {
    try {
      return decodeURIComponent(p);
    } catch {
      return p;
    }
  });
  const [a, b] = parts;
  if (a === "result" && b) return { page: "result", workload: b, params };
  if (a === "chip" && b) return { page: "chip", silicon: b, params };
  if (a === "chips") return { page: "chips", params };
  if (a === "run") return { page: "run", params };
  if (a === "records") return { page: "records", params };
  if (a === "method" && b === "changes") return { page: "changes", params };
  if (a === "method") return { page: "method", params };
  if (a === "contributors") return { page: "contributors", params };
  if (a === "customers") return { page: "customers", params };
  if (a === "w" && b) return { page: "home", workload: b, params };
  return { page: "home", params };
}

export const query = (params: Record<string, string | number | undefined | null>) => {
  const s = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") s.set(k, String(v));
  const out = s.toString();
  return out ? `?${out}` : "";
};

export const href = {
  home: (workload?: string, q = "") => (workload ? `#/w/${workload}${q}` : "#/"),
  result: (workload: string, q = "") => `#/result/${workload}${q}`,
  run: (q = "") => `#/run${q}`,
  chips: "#/chips",
  chip: (silicon: string) => `#/chip/${silicon}`,
  records: (q = "") => `#/records${q}`,
  method: "#/method",
  changes: "#/method/changes",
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

/** Moves to a hash without adding a history entry for every select change. */
export function go(hash: string, replace = false) {
  if (replace) {
    history.replaceState(null, "", hash);
    dispatchEvent(new HashChangeEvent("hashchange"));
  } else location.hash = hash;
}
