export default function About() {
  return (
    <section>
      <h2>About FabricOps</h2>
      <p>
        FabricOps is an independent portfolio project: an evidence-grounded assistant for investigating infrastructure
        incidents, simulated or replayed from a public trace. It collects read-only telemetry, retrieves runbooks, asks a language model for
        hypotheses, and checks every claim against the evidence it was given.
      </p>
      <ul>
        <li>
          Four of the seven scenarios replay real, historical data: one hour of a few machines from Microsoft&apos;s public
          Philly GPU cluster trace (2017, three scenarios) or Alibaba&apos;s GPU cluster trace (2020, one scenario), both
          CC BY 4.0. The other three are synthetic reference scenarios, labelled as such. Nothing here touches live
          infrastructure.
        </li>
        <li>Hypotheses are suggestions for a human to review. They are not diagnoses.</li>
        <li>When evidence is stale or missing, FabricOps abstains and says what it needs.</li>
        <li>It only proposes next steps. It has no way to run them, and approving a proposal only records a decision.</li>
        <li>There is no sign-in. Visitors choose Owner or Reviewer; both can do everything, and the name only records who did what.</li>
        <li>Investigations are limited per visitor per hour and for the whole site per day, because each one can call a paid model.</li>
      </ul>
      <h3>Data credit</h3>
      <p>
        The real-data scenario uses{' '}
        <a href="https://github.com/alibaba/clusterdata/tree/master/cluster-trace-gpu-v2020" target="_blank" rel="noreferrer">
          cluster-trace-gpu-v2020
        </a>{' '}
        by Alibaba Group, licensed under{' '}
        <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0</a>. FabricOps
        kept a small slice, converted its units and renamed its metrics; the full list of changes is shown when you pick
        that scenario. Paper: Weng et al., MLaaS in the Wild, NSDI 2022.
      </p>
    </section>
  )
}
