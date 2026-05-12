You are an expert data scientist and blockchain analyst.  
Your task: design and implement a minimal but extensible **Sybil / airdrop hunter detection pipeline** for a given EVM‑like chain (Enjin in my case, but keep it chain‑agnostic where possible). The goal is to identify wallet clusters that are likely controlled by the same actor and primarily used for airdrop hunting.

Use the following research‑backed guidelines and constraints:

1. Problem definition  
   - Focus on **Sybil addresses / airdrop hunters**, not generic fraud.  
   - Treat Sybil wallets as those that:  
     - Have short lifetimes and bursty activity around campaign windows.  
     - Are funded in a coordinated way (same funders, similar timestamps, similar amounts).  
     - Perform highly repetitive, low‑value actions to qualify for rewards.  
     - Show limited “organic” behavior outside those campaigns.  

2. Data model  
   - Build a **transaction / interaction graph**: nodes = addresses, edges = transfers and contract calls.  
   - For each address, derive a **lifecycle timeline**:  
     - First funding tx (who funded, when, how much)  
     - First gas acquisition or first contract interaction  
     - Airdrop‑relevant interactions (e.g. specific contracts, methods, or tags)  
     - Last activity timestamp and activity span  

3. Feature engineering  
   Implement feature extraction functions that can be reused in modeling or heuristic scoring. At minimum include:

   - Lifecycle features:  
     - Account age  
     - Time from funding to first interaction  
     - Number of active days  
     - Burstiness (e.g. Gini or simple ratio: active days vs lifespan)

   - Funding & flow patterns:  
     - Number and diversity of funders  
     - Presence of shared funders across many addresses  
     - Fan‑out and fan‑in patterns (star, tree, chains)  
     - Whether funds are later consolidated into a small set of “collector” wallets

   - Behavioral / usage diversity:  
     - Number of unique counterparties (addresses interacted with)  
     - Number of distinct contracts interacted with  
     - Distribution of called methods or event types  
     - Block and time diversity (how many distinct blocks, how evenly spread over time)

   - Economic intensity:  
     - Total value transacted, total gas spent  
     - Ratio of gas spent to rewards potentially received  
     - Typical transaction value vs gas fees

   - Campaign‑level patterns:  
     - Number of distinct airdrop / campaign contracts interacted with  
     - Fraction of activity that is campaign‑related vs “normal” use  
     - Synchronized spikes of identical actions across many addresses

4. Labeling and modeling (design the interface, don’t assume labels already exist)  
   - Assume a **small seed set of labeled Sybil vs non‑Sybil addresses** can be created from obvious clusters (e.g. many addresses funded by one wallet and only ever interacting with one contract).  
   - Design the code so it can:  
     - Ingest a labeled dataset `{address, features, label}`  
     - Train a tabular model (e.g. LightGBM / XGBoost) to output a Sybil score  
   - Also support pure **heuristic scoring** when labels are missing: combine feature thresholds into a score from 0–1.

5. Clustering / graph‑based signals  
   - Add functions that, given an address graph, can:  
     - Detect groups of addresses sharing funders and similar lifecycles.  
     - Compute simple community detection or connected components around known Sybil seed nodes.  
   - Return clusters with a cluster‑level Sybil score (e.g. average or max of member scores).

6. API / architecture requirements  
   - Implement everything as composable, testable components:  
     - Data loading / extraction layer (placeholder if raw data is not present).  
     - Feature extraction module (pure functions where possible).  
     - Scoring module (heuristic + model‑based).  
     - Cluster analysis module.  
   - Design the code **so it is easy to plug in an Enjin‑specific indexer later**: work against generic abstractions like `get_transactions_for_address(address)` and `get_contract_interactions(address)`.

7. Output  
   - Provide:  
     - A clear high‑level description of the pipeline.  
     - Concrete function signatures and example usage.  
     - Example pseudocode or code stubs that show how to:  
       - Load addresses of interest  
       - Build features  
       - Score addresses  
       - Group them into suspicious clusters  
   - Emphasize extensibility so new heuristics and features can be added as attackers adapt.

8. Bubble / network map visualization
Design and implement a minimal, extensible visualization layer for wallet clusters:

- Represent each wallet as a bubble (node) and fund flows as edges.
- Bubble size should be configurable (e.g. by token balance, total volume, or Sybil score).
- Support basic layouts: force‑directed / spring layout for local clusters; optionally circular or radial layout for campaign‑level overviews.
- Allow grouping of highly connected addresses into “cluster bubbles” (similar to Bubblemaps’ cluster view / magic nodes concept).
- Provide an interface so the scoring / clustering module can output a graph in a standard format (e.g. nodes + edges with attributes) that the visualization module consumes.
- The initial implementation can use a browser‑based JS library (e.g. D3.js, Cytoscape.js) or a Python stack (e.g. Plotly, pyvis) as long as:
  - It’s easy to render a local HTML file for interactive exploration.
  - Adding more node/edge attributes (e.g. labels for “funding hub”, “collector”, “candidate Sybil”) remains straightforward.
- Include a simple example script that, given a handful of suspicious clusters and their features, exports an interactive bubble/network map.

Start by proposing a simple, modular Python package layout for this pipeline, then implement the core data structures and feature extraction interfaces.