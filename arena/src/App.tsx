import { useEffect } from "react";
import { Leaderboard } from "./components/Leaderboard";
import { Footer, Header } from "./components/Shell";
import { Diffs, WorkloadForm } from "./components/WorkloadForm";
import { specFromParams, useBoard } from "./lib/data";
import { href, useRoute, type Params } from "./lib/route";
import type { Spec } from "./lib/types";
import { ChipPage } from "./pages/Chip";
import { Chips } from "./pages/Chips";
import { Disclosure } from "./pages/Disclosure";
import { Changes, Method } from "./pages/Method";
import { Records } from "./pages/Records";
import { Result } from "./pages/Result";

function Board({ spec, ignored }: { spec: Spec; ignored: string[] }) {
  const w = useBoard(spec);
  return <Leaderboard current={w} ignored={ignored} />;
}

function Home({ id, params }: { id?: string; params: Params }) {
  const parsed = specFromParams(id, params);
  if (!parsed)
    return (
      <main className="wrap">
        <p className="empty">
          No workload called “{id}”. <a href={href.home()}>Back to the leaderboard</a>.
        </p>
      </main>
    );
  return (
    <main className="wrap home">
      <WorkloadForm current={parsed.spec} />
      <Board spec={parsed.spec} ignored={parsed.ignored} />
      <Diffs />
    </main>
  );
}

function Run({ params }: { params: Params }) {
  const parsed = specFromParams(params.m ? "custom" : undefined, params)!;
  return (
    <main className="wrap run">
      <WorkloadForm current={parsed.spec} full />
    </main>
  );
}

export function App() {
  const route = useRoute();
  const key = route.page + ("workload" in route ? route.workload ?? "" : "") + ("silicon" in route ? route.silicon : "");
  useEffect(() => {
    if (route.page !== "home") scrollTo(0, 0);
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <>
      <Header />
      {route.page === "home" && <Home id={route.workload} params={route.params} />}
      {route.page === "result" && <Result id={route.workload} params={route.params} />}
      {route.page === "run" && <Run params={route.params} />}
      {route.page === "chips" && <Chips />}
      {route.page === "chip" && <ChipPage silicon={route.silicon} />}
      {route.page === "records" && <Records params={route.params} />}
      {route.page === "method" && <Method />}
      {route.page === "changes" && <Changes />}
      {(route.page === "contributors" || route.page === "customers") && <Disclosure kind={route.page} />}
      <Footer />
    </>
  );
}
