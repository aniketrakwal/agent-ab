<!-- Source: github.com/Flagsmith/flagsmith, docs/docs/experimentation/set-up-with-a-coding-agent.mdx (main, fetched 2026-11-27).
     Step 7 = lines 95-106, warnings (the "After it runs" list of common causes) = lines 124-131. Copied verbatim. -->

7. Plan the code changes and show them to me. Don't edit anything until I confirm. Then:
   - Install or upgrade the SDK and initialise it with events enabled, using the environment key the app already
     uses for flags. For a local instance, also set the page's two self-hosted options: the API URL
     http://localhost:8000/api/v1/ and, in place of the event ingestion service URL, http://localhost:8000/api/
     (the local instance receives events itself).
   - Identify the user, then get the experiment flag (for example `getExperimentFlag`, or `useExperiment` in React)
     where the user actually sees the variation, and render by its value.
   - Track the conversion event where success happens.
   - Send buffered events before the app exits, as the page shows for this SDK.
   Keep keys out of source control, following how the app already handles configuration. Once the changes are in,
   start the experiment with `POST api/v1/environments/<environment key>/experiments/<id>/start/` and check its
   status is `running`.

If the agent stops on an error, the most common causes are:

- **No exposures recorded**: a variation has no key, the user isn't identified before the experiment flag is requested,
  or the process exited before buffered events were sent.
- **Conversions not counted**: the event name doesn't exactly match the metric's event, or the event was sent with a
  different identifier from the exposure.
- **Events not arriving on a local instance**: the SDK is still sending to Flagsmith Cloud. Set the SDK's events URL to
  `http://localhost:8000/api/`.
