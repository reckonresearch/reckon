import { useEffect } from "react";
import { Leaderboard } from "./components/Leaderboard";
import { Footer, Header } from "./components/Shell";
import { WorkloadForm } from "./components/WorkloadForm";
import { workloadById, workloads } from "./lib/data";
import { useRoute } from "./lib/route";
import { ChipPage } from "./pages/Chip";
import { Disclosure } from "./pages/Disclosure";
import { Result } from "./pages/Result";

function Home({ id }: { id?: string }) {
  const w = (id && workloadById(id)) || workloads[0];
  return (
    <main className="wrap home">
      <WorkloadForm current={w} />
      <Leaderboard current={w} />
    </main>
  );
}

export function App() {
  const route = useRoute();
  useEffect(() => {
    if (route.page !== "home") scrollTo(0, 0);
  }, [route]);
  return (
    <>
      <Header />
      {route.page === "home" && <Home id={route.workload} />}
      {route.page === "result" && <Result id={route.workload} />}
      {route.page === "chip" && <ChipPage silicon={route.silicon} />}
      {(route.page === "contributors" || route.page === "customers") && <Disclosure kind={route.page} />}
      <Footer />
    </>
  );
}
