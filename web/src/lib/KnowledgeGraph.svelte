<script lang="ts">
  /**
   * Read-only visualization of the entities and relationships returned by one raw
   * retrieval (docs/PLAN_RETRIEVAL_GRAPH.md). The component renders only the records the
   * server already filtered; it never issues a request and never changes the response.
   *
   * Cytoscape.js is bundled locally and loaded on demand so other pages do not carry it.
   * The graph is the visual overview; the list view is the complete keyboard-operable
   * equivalent and both feed the same detail panel. Canvas colors are resolved from the
   * semantic design tokens with getComputedStyle (Cytoscape cannot parse OKLCH directly).
   */
  import type cytoscape from 'cytoscape';
  import type {
    Core,
    CoseLayoutOptions,
    ElementDefinition,
    StylesheetJson,
  } from 'cytoscape';
  import type { RawRetrievalResponse } from '$lib/api';
  import {
    buildRetrievalGraph,
    type GraphEdge,
    type GraphNode,
    type RetrievalGraphModel,
    type SourceDocumentRef,
  } from '$lib/retrieval-graph';
  import { t } from '$lib/i18n';

  let { result }: { result: RawRetrievalResponse } = $props();

  const tr = $derived($t);
  const model: RetrievalGraphModel = $derived(buildRetrievalGraph(result));

  type View = 'graph' | 'list';
  type Selection = { kind: 'node'; id: string } | { kind: 'edge'; id: string } | null;

  const FIT_PADDING = 32;
  const ZOOM_STEP = 1.25;
  const MIN_ZOOM = 0.2;
  const MAX_ZOOM = 3;

  let view = $state<View>('graph');
  let selected = $state<Selection>(null);
  let zoomPercent = $state(100);
  let reducedMotion = $state(false);
  let renderFailed = $state(false);
  let graphReady = $state(false);
  let canvasEl = $state<HTMLDivElement | null>(null);

  // Non-reactive instance handles: Cytoscape objects must not be proxied by $state.
  let cy: Core | null = null;
  let initialPositions = new Map<string, { x: number; y: number }>();
  let initialization = 0;

  const selectedNode: GraphNode | null = $derived.by(() => {
    const current = selected;
    if (!current || current.kind !== 'node') return null;
    return model.nodes.find((node) => node.id === current.id) ?? null;
  });

  const selectedEdge: GraphEdge | null = $derived.by(() => {
    const current = selected;
    if (!current || current.kind !== 'edge') return null;
    return model.edges.find((edge) => edge.id === current.id) ?? null;
  });

  // Endpoint-only nodes stand for relation endpoints without an entity record; they are
  // counted separately from entities so the counts never claim an entity was returned.
  const entityCount = $derived(model.nodes.filter((node) => !node.endpointOnly).length);
  const endpointOnlyCount = $derived(model.nodes.filter((node) => node.endpointOnly).length);

  interface GraphColors {
    accent: string;
    accentHover: string;
    focus: string;
    surfaceRaised: string;
    surfaceSelected: string;
    text: string;
    textSecondary: string;
  }

  function initialPosition(index: number, total: number): { x: number; y: number } {
    // Deterministic start for COSE (randomize: false): a circle ordered like the input.
    if (total <= 1) return { x: 0, y: 0 };
    const radius = Math.max(100, total * 16);
    const angle = (2 * Math.PI * index) / total;
    return { x: Math.cos(angle) * radius, y: Math.sin(angle) * radius };
  }

  function layoutOptions(): CoseLayoutOptions {
    return {
      name: 'cose',
      animate: false,
      randomize: false,
      fit: true,
      padding: FIT_PADDING,
      componentSpacing: 90,
      nodeOverlap: 8,
      nodeRepulsion: 4500,
      idealEdgeLength: 70,
      edgeElasticity: 100,
      gravity: 1,
      nestingFactor: 1.2,
      numIter: 800,
      initialTemp: 160,
      coolingFactor: 0.95,
      minTemp: 1,
      nodeDimensionsIncludeLabels: true,
    };
  }

  /** Convert any CSS color (including OKLCH tokens) to a concrete canvas RGB color. */
  function concreteColor(raw: string): string {
    const probe = document.createElement('canvas');
    probe.width = 1;
    probe.height = 1;
    const context = probe.getContext('2d', { willReadFrequently: true });
    if (!context) throw new Error('2D canvas unavailable');
    context.clearRect(0, 0, 1, 1);
    context.fillStyle = raw;
    context.fillRect(0, 0, 1, 1);
    const data = context.getImageData(0, 0, 1, 1).data;
    const r = data[0] ?? 0;
    const g = data[1] ?? 0;
    const b = data[2] ?? 0;
    const alpha = (data[3] ?? 255) / 255;
    return alpha === 1 ? `rgb(${r}, ${g}, ${b})` : `rgba(${r}, ${g}, ${b}, ${alpha.toFixed(3)})`;
  }

  function resolveColors(host: HTMLElement): GraphColors {
    const style = getComputedStyle(host);
    const read = (name: string): string => {
      const value = style.getPropertyValue(name).trim();
      if (!value) throw new Error(`missing semantic token ${name}`);
      return concreteColor(value);
    };
    return {
      accent: read('--accent'),
      accentHover: read('--accent-hover'),
      focus: read('--focus'),
      surfaceRaised: read('--surface-raised'),
      surfaceSelected: read('--surface-selected'),
      text: read('--text'),
      textSecondary: read('--text-secondary'),
    };
  }

  function graphStyles(colors: GraphColors): StylesheetJson {
    return [
      {
        selector: 'node',
        style: {
          'background-color': colors.accent,
          'border-color': colors.accentHover,
          'border-width': 1,
          width: 32,
          height: 32,
          label: 'data(label)',
          color: colors.text,
          'font-family': 'Noto Sans, Segoe UI, sans-serif',
          'font-size': 14,
          'font-weight': 600,
          'text-valign': 'bottom',
          'text-halign': 'center',
          'text-margin-y': 7,
          'text-wrap': 'ellipsis',
          'text-max-width': '150px',
          'text-overflow-wrap': 'anywhere',
          'overlay-opacity': 0,
        },
      },
      {
        selector: 'node.endpoint-only',
        style: {
          'background-color': colors.surfaceRaised,
          'border-color': colors.accent,
          'border-width': 2,
          'border-style': 'dashed',
        },
      },
      {
        selector: 'node.selected',
        style: {
          'background-color': colors.accentHover,
          'border-color': colors.focus,
          'border-width': 3,
        },
      },
      {
        selector: 'node.endpoint-only.selected',
        style: {
          'background-color': colors.surfaceSelected,
          'border-color': colors.focus,
        },
      },
      {
        selector: 'edge',
        style: {
          'line-color': colors.textSecondary,
          width: 1.5,
          'curve-style': 'bezier',
          'target-arrow-shape': 'none',
          'source-arrow-shape': 'none',
          'overlay-opacity': 0,
        },
      },
      {
        selector: 'edge.selected',
        style: {
          'line-color': colors.accent,
          width: 3,
        },
      },
    ];
  }

  function syncCytoscapeSelection(): void {
    if (!cy) return;
    cy.batch(() => {
      cy!.elements().removeClass('selected');
      if (!selected) return;
      const target = cy!.getElementById(selected.id);
      if (target.length > 0) target.addClass('selected');
    });
  }

  function select(kind: 'node' | 'edge', id: string): void {
    selected = { kind, id };
  }

  function clearSelection(): void {
    selected = null;
  }

  function isSelected(kind: 'node' | 'edge', id: string): boolean {
    return selected?.kind === kind && selected.id === id;
  }

  function setView(next: View): void {
    if (view === next) return;
    view = next;
    if (next === 'graph') {
      // The canvas was hidden (display: none); resize and fit once it is visible again.
      requestAnimationFrame(() => {
        if (!cy) return;
        cy.resize();
        cy.fit(undefined, FIT_PADDING);
        zoomPercent = Math.round(cy.zoom() * 100);
      });
    }
  }

  function zoomBy(factor: number): void {
    if (!cy) return;
    const instance = cy;
    const nextLevel = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, instance.zoom() * factor));
    const container = instance.container();
    const width = container?.clientWidth ?? 0;
    const height = container?.clientHeight ?? 0;
    if (width > 0 && height > 0) {
      instance.zoom({ level: nextLevel, renderedPosition: { x: width / 2, y: height / 2 } });
    } else {
      instance.zoom(nextLevel);
    }
    zoomPercent = Math.round(instance.zoom() * 100);
  }

  function zoomIn(): void {
    zoomBy(ZOOM_STEP);
  }

  function zoomOut(): void {
    zoomBy(1 / ZOOM_STEP);
  }

  function fitGraph(): void {
    if (!cy) return;
    cy.fit(undefined, FIT_PADDING);
    zoomPercent = Math.round(cy.zoom() * 100);
  }

  function resetLayout(): void {
    if (!cy) return;
    const instance = cy;
    instance.nodes().forEach((node) => {
      const position = initialPositions.get(node.id());
      // Copy: Cytoscape mutates the position objects it is given during layout.
      if (position) node.position({ x: position.x, y: position.y });
    });
    const runner = instance.layout(layoutOptions());
    runner.one('layoutstop', () => {
      instance.fit(undefined, FIT_PADDING);
      zoomPercent = Math.round(instance.zoom() * 100);
    });
    runner.run();
    zoomPercent = Math.round(instance.zoom() * 100);
  }

  // One renderer per result: the old instance and its listeners are destroyed first, so a
  // new submission can never leave the previous graph, selection or positions behind.
  $effect(() => {
    const currentModel = model;
    const host = canvasEl;
    const runToken = ++initialization;
    selected = null;
    view = 'graph';
    zoomPercent = 100;
    renderFailed = false;
    graphReady = false;

    if (!host) return;
    const container: HTMLDivElement = host;

    let alive = true;
    let instance: Core | null = null;
    let resizeObserver: ResizeObserver | null = null;
    let motionQuery: MediaQueryList | null = null;
    let onMotionChange: ((event: MediaQueryListEvent) => void) | null = null;

    const updateZoomReadout = (): void => {
      if (instance) zoomPercent = Math.round(instance.zoom() * 100);
    };

    const fit = (): void => {
      if (!instance) return;
      instance.fit(undefined, FIT_PADDING);
      updateZoomReadout();
    };

    async function start(): Promise<void> {
      if (typeof window === 'undefined') return;
      motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
      reducedMotion = motionQuery.matches;
      onMotionChange = (event) => {
        reducedMotion = event.matches;
      };
      motionQuery.addEventListener('change', onMotionChange);

      let cytoscapeLib: typeof cytoscape;
      try {
        const loaded = await import('cytoscape');
        cytoscapeLib = (loaded as unknown as { default: typeof cytoscape }).default;
      } catch {
        if (alive && runToken === initialization) renderFailed = true;
        return;
      }
      if (!alive || runToken !== initialization) return;

      let colors: GraphColors;
      try {
        colors = resolveColors(container);
      } catch {
        renderFailed = true;
        return;
      }

      initialPositions = new Map(
        currentModel.nodes.map((node, index) => [
          node.id,
          initialPosition(index, currentModel.nodes.length),
        ]),
      );

      const elements: ElementDefinition[] = [
        ...currentModel.nodes.map((node) => ({
          group: 'nodes' as const,
          data: {
            id: node.id,
            label: node.name,
            endpointOnly: node.endpointOnly ? 'yes' : 'no',
          },
          // Copy: Cytoscape mutates the position objects it is given during layout.
          position: { ...(initialPositions.get(node.id) ?? { x: 0, y: 0 }) },
          classes: node.endpointOnly ? 'endpoint-only' : 'entity',
        })),
        ...currentModel.edges.map((edge) => ({
          group: 'edges' as const,
          data: { id: edge.id, source: edge.sourceId, target: edge.targetId },
        })),
      ];

      let core: Core;
      try {
        core = cytoscapeLib({
          container,
          elements,
          style: graphStyles(colors),
          // The COSE layout runs explicitly below, after the tap handlers and layoutstop
          // listener are attached, so initial and reset layouts take the same path.
          layout: { name: 'preset', fit: false },
          minZoom: MIN_ZOOM,
          maxZoom: MAX_ZOOM,
          // The controls own zoom, fit and layout; the list owns keyboard selection. No
          // pointer-only pan/drag/box action is offered, so nothing lacks a keyboard path.
          userZoomingEnabled: false,
          userPanningEnabled: false,
          boxSelectionEnabled: false,
          autoungrabify: true,
          autounselectify: true,
        });
      } catch {
        renderFailed = true;
        return;
      }
      instance = core;
      cy = core;
      syncCytoscapeSelection();

      core.on('tap', 'node', (event) => {
        select('node', String(event.target.id()));
      });
      core.on('tap', 'edge', (event) => {
        select('edge', String(event.target.id()));
      });
      core.on('tap', (event) => {
        if (event.target === core) clearSelection();
      });
      const initialLayout = core.layout(layoutOptions());
      initialLayout.one('layoutstop', () => {
        if (!alive) return;
        core.fit(undefined, FIT_PADDING);
        zoomPercent = Math.round(core.zoom() * 100);
        graphReady = true;
      });
      initialLayout.run();

      resizeObserver = new ResizeObserver(() => {
        if (!alive) return;
        if (container.clientWidth < 8 || container.clientHeight < 8) return;
        core.resize();
        core.fit(undefined, FIT_PADDING);
        zoomPercent = Math.round(core.zoom() * 100);
      });
      resizeObserver.observe(container);
    }

    void start();

    return () => {
      alive = false;
      resizeObserver?.disconnect();
      if (motionQuery && onMotionChange) {
        motionQuery.removeEventListener('change', onMotionChange);
      }
      motionQuery = null;
      onMotionChange = null;
      if (instance) instance.destroy();
      if (cy === instance) cy = null;
    };
  });

  $effect(() => {
    // Runs whenever the selection changes; cy is a non-reactive handle and may be null
    // until the async renderer is ready (the init path syncs once after creation).
    syncCytoscapeSelection();
  });

</script>

{#snippet sourceList(sources: SourceDocumentRef[])}
  <ul class="source-list">
    {#each sources as source (source.key)}
      <li>
        {#if source.url}
          <a href={source.url} target="_blank" rel="noreferrer">{source.title ?? source.key}</a>
        {:else}
          <span>{source.title ?? source.key}</span>
        {/if}
        {#if source.publisher}
          <span class="source-publisher">{source.publisher}</span>
        {/if}
      </li>
    {/each}
  </ul>
{/snippet}

<section class="graph-panel panel" aria-labelledby="retrieval-graph-heading">
  <header class="graph-head">
    <div class="graph-heading">
      <h2 id="retrieval-graph-heading">{tr('raw.graph.title')}</h2>
      <p class="graph-subtitle">{tr('raw.graph.subtitle')}</p>
    </div>
    <p class="graph-counts">
      {tr('raw.graph.counts', {
        entities: entityCount,
        relationships: model.edges.length,
      })}{#if endpointOnlyCount > 0}{' · '}{tr('raw.graph.counts_endpoint_only', {
          count: endpointOnlyCount,
        })}{/if}
    </p>
  </header>

  {#if model.notDrawable.entities > 0 || model.notDrawable.relationships > 0}
    <p class="graph-note" role="note">
      {tr('raw.graph.not_drawable', {
        entities: model.notDrawable.entities,
        relationships: model.notDrawable.relationships,
      })}
    </p>
  {/if}

  {#if model.nodes.length === 0 && model.edges.length === 0}
    <p class="graph-empty">{tr('raw.graph.none_drawable')}</p>
  {:else}
    <div class="graph-toolbar">
      <div class="tab-group" role="group" aria-label={tr('raw.graph.view')}>
        <button
          type="button"
          class="tab"
          aria-pressed={view === 'graph'}
          onclick={() => setView('graph')}
        >
          {tr('raw.graph.view_graph')}
        </button>
        <button
          type="button"
          class="tab"
          aria-pressed={view === 'list'}
          onclick={() => setView('list')}
        >
          {tr('raw.graph.view_list')}
        </button>
      </div>
      {#if view === 'graph'}
        <div class="graph-actions" role="group" aria-label={tr('raw.graph.toolbar')}>
          <button type="button" class="btn btn-secondary graph-action" onclick={zoomIn}>
            {tr('raw.graph.zoom_in')}
          </button>
          <button type="button" class="btn btn-secondary graph-action" onclick={zoomOut}>
            {tr('raw.graph.zoom_out')}
          </button>
          <button type="button" class="btn btn-secondary graph-action" onclick={fitGraph}>
            {tr('raw.graph.fit')}
          </button>
          <button type="button" class="btn btn-secondary graph-action" onclick={resetLayout}>
            {tr('raw.graph.reset_layout')}
          </button>
          <span class="zoom-readout" data-testid="zoom-readout">
            {tr('raw.graph.zoom_status', { percent: zoomPercent })}
          </span>
        </div>
      {/if}
    </div>

    {#if renderFailed}
      <p class="graph-note" role="alert">{tr('raw.graph.render_failed')}</p>
    {/if}

    <div class="graph-body">
      <div
        class="graph-stage"
        data-view={view}
        data-motion={reducedMotion ? 'reduced' : 'full'}
        data-ready={graphReady ? 'true' : 'false'}
      >
        <div class="graph-canvas-wrap" hidden={view !== 'graph'}>
          <div
            class="graph-canvas"
            bind:this={canvasEl}
            role="img"
            aria-label={endpointOnlyCount > 0
              ? tr('raw.graph.canvas_label_endpoints', {
                  entities: entityCount,
                  endpointOnly: endpointOnlyCount,
                  relationships: model.edges.length,
                })
              : tr('raw.graph.canvas_label', {
                  entities: entityCount,
                  relationships: model.edges.length,
                })}
            aria-describedby="retrieval-graph-canvas-hint"
          ></div>
          <p class="visually-hidden" id="retrieval-graph-canvas-hint">
            {tr('raw.graph.canvas_hint')}
          </p>
        </div>

        <div class="graph-list" hidden={view !== 'list'}>
          <section class="graph-group" aria-labelledby="retrieval-graph-entities">
            <h3 id="retrieval-graph-entities">
              {tr('raw.graph.entities', { count: entityCount })}
            </h3>
            {#if entityCount === 0}
              <p class="graph-group-empty">{tr('raw.graph.no_entities')}</p>
            {:else}
              <div class="graph-rows">
                {#each model.nodes.filter((node) => !node.endpointOnly) as node (node.id)}
                  <button
                    type="button"
                    class="graph-row"
                    aria-pressed={isSelected('node', node.id)}
                    onclick={() => select('node', node.id)}
                  >
                    <span class="graph-row-head">
                      <span class="graph-row-title">{node.name}</span>
                    </span>
                    {#if node.entityTypes.length}
                      <span class="graph-row-meta">
                        {tr('raw.graph.type')}: {node.entityTypes.join(', ')}
                      </span>
                    {/if}
                    {#each node.descriptions as description, index (index)}
                      <span class="graph-row-text">{description}</span>
                    {/each}
                    {#if node.keywords.length}
                      <span class="graph-row-meta">
                        {tr('raw.graph.keywords')}: {node.keywords.join(', ')}
                      </span>
                    {/if}
                    {#if node.weight != null}
                      <span class="graph-row-meta">
                        {tr('raw.graph.weight')}: {node.weight}
                      </span>
                    {/if}
                  </button>
                {/each}
              </div>
            {/if}
          </section>

          {#if endpointOnlyCount > 0}
            <section class="graph-group" aria-labelledby="retrieval-graph-endpoint-only">
              <h3 id="retrieval-graph-endpoint-only">
                {tr('raw.graph.endpoint_only_nodes', { count: endpointOnlyCount })}
              </h3>
              <div class="graph-rows">
                {#each model.nodes.filter((node) => node.endpointOnly) as node (node.id)}
                  <button
                    type="button"
                    class="graph-row"
                    aria-pressed={isSelected('node', node.id)}
                    onclick={() => select('node', node.id)}
                  >
                    <span class="graph-row-head">
                      <span class="graph-row-title">{node.name}</span>
                      <span class="status-badge">{tr('raw.graph.endpoint_only')}</span>
                    </span>
                  </button>
                {/each}
              </div>
            </section>
          {/if}

          <section class="graph-group" aria-labelledby="retrieval-graph-relationships">
            <h3 id="retrieval-graph-relationships">
              {tr('raw.graph.relationships', { count: model.edges.length })}
            </h3>
            {#if model.edges.length === 0}
              <p class="graph-group-empty">{tr('raw.graph.no_relationships')}</p>
            {:else}
              <div class="graph-rows">
                {#each model.edges as edge (edge.id)}
                  <button
                    type="button"
                    class="graph-row"
                    aria-pressed={isSelected('edge', edge.id)}
                    onclick={() => select('edge', edge.id)}
                  >
                    <span class="graph-row-head">
                      <span class="graph-row-title">{edge.sourceName} ↔ {edge.targetName}</span>
                    </span>
                    {#each edge.descriptions as description, index (index)}
                      <span class="graph-row-text">{description}</span>
                    {/each}
                    {#if edge.keywords.length}
                      <span class="graph-row-meta">
                        {tr('raw.graph.keywords')}: {edge.keywords.join(', ')}
                      </span>
                    {/if}
                    {#if edge.weight != null}
                      <span class="graph-row-meta">
                        {tr('raw.graph.weight')}: {edge.weight}
                      </span>
                    {/if}
                  </button>
                {/each}
              </div>
            {/if}
          </section>
        </div>
      </div>

      <aside class="graph-detail panel" aria-label={tr('raw.graph.details')} aria-live="polite">
        {#if selectedNode}
          {@const node = selectedNode}
          <div class="detail-head">
            <div class="detail-badges">
              {#if node.endpointOnly}
                <span class="status-badge" data-tone="accent">{tr('raw.graph.endpoint_only')}</span>
              {:else}
                <span class="status-badge" data-tone="accent">{tr('raw.graph.entity')}</span>
              {/if}
            </div>
            <button type="button" class="btn btn-secondary clear-selection" onclick={clearSelection}>
              {tr('raw.graph.clear_selection')}
            </button>
          </div>
          <h3 class="detail-title">{node.name}</h3>
          {#if node.endpointOnly}
            <p class="detail-note">{tr('raw.graph.endpoint_only_note')}</p>
          {/if}
          <dl class="detail-list">
            {#if node.entityTypes.length}
              <div class="detail-row">
                <dt>{tr('raw.graph.type')}</dt>
                <dd>{node.entityTypes.join(', ')}</dd>
              </div>
            {/if}
            {#if node.descriptions.length}
              <div class="detail-row">
                <dt>{tr('raw.graph.description')}</dt>
                <dd>
                  {#each node.descriptions as description, index (index)}
                    <p>{description}</p>
                  {/each}
                </dd>
              </div>
            {/if}
            {#if node.keywords.length}
              <div class="detail-row">
                <dt>{tr('raw.graph.keywords')}</dt>
                <dd>{node.keywords.join(', ')}</dd>
              </div>
            {/if}
            {#if node.weight != null}
              <div class="detail-row">
                <dt>{tr('raw.graph.weight')}</dt>
                <dd>{node.weight}</dd>
              </div>
            {/if}
            {#if node.sources.length}
              <div class="detail-row">
                <dt>{tr('raw.graph.sources')}</dt>
                <dd>{@render sourceList(node.sources)}</dd>
              </div>
            {/if}
          </dl>
        {:else if selectedEdge}
          {@const edge = selectedEdge}
          <div class="detail-head">
            <div class="detail-badges">
              <span class="status-badge" data-tone="accent">{tr('raw.graph.relationship')}</span>
            </div>
            <button type="button" class="btn btn-secondary clear-selection" onclick={clearSelection}>
              {tr('raw.graph.clear_selection')}
            </button>
          </div>
          <h3 class="detail-title">{edge.sourceName} ↔ {edge.targetName}</h3>
          <dl class="detail-list">
            <div class="detail-row">
              <dt>{tr('raw.graph.endpoints')}</dt>
              <dd>{edge.sourceName} ↔ {edge.targetName}</dd>
            </div>
            {#if edge.descriptions.length}
              <div class="detail-row">
                <dt>{tr('raw.graph.description')}</dt>
                <dd>
                  {#each edge.descriptions as description, index (index)}
                    <p>{description}</p>
                  {/each}
                </dd>
              </div>
            {/if}
            {#if edge.keywords.length}
              <div class="detail-row">
                <dt>{tr('raw.graph.keywords')}</dt>
                <dd>{edge.keywords.join(', ')}</dd>
              </div>
            {/if}
            {#if edge.weight != null}
              <div class="detail-row">
                <dt>{tr('raw.graph.weight')}</dt>
                <dd>{edge.weight}</dd>
              </div>
            {/if}
            {#if edge.sources.length}
              <div class="detail-row">
                <dt>{tr('raw.graph.sources')}</dt>
                <dd>{@render sourceList(edge.sources)}</dd>
              </div>
            {/if}
          </dl>
        {:else}
          <p class="graph-hint">{tr('raw.graph.select_hint')}</p>
        {/if}
      </aside>
    </div>
  {/if}
</section>

<style>
  .graph-panel {
    display: grid;
    gap: 0.85rem;
    min-width: 0;
    padding: 1.1rem 1.25rem;
  }
  .graph-head {
    display: flex;
    flex-wrap: wrap;
    align-items: start;
    justify-content: space-between;
    gap: 0.5rem 1rem;
    min-width: 0;
  }
  .graph-heading {
    display: grid;
    gap: 0.25rem;
    min-width: 0;
  }
  .graph-heading h2 {
    margin: 0;
    font-size: clamp(1.2rem, 2vw, 1.5rem);
    line-height: 1.2;
  }
  .graph-subtitle {
    margin: 0;
    max-width: 65ch;
    color: var(--text-secondary);
    font-size: 0.86rem;
    line-height: 1.45;
    overflow-wrap: anywhere;
  }
  .graph-counts {
    margin: 0;
    color: var(--text-secondary);
    font-size: 0.82rem;
    font-variant-numeric: tabular-nums;
    overflow-wrap: anywhere;
  }
  .graph-note {
    margin: 0;
    padding: 0.55rem 0.75rem;
    border-left: 3px solid var(--accent);
    border-radius: var(--radius-small);
    background: var(--surface-selected);
    color: var(--text);
    font-size: 0.82rem;
    overflow-wrap: anywhere;
  }
  .graph-empty {
    margin: 0;
    padding: 1rem;
    border: 1px dashed var(--border);
    border-radius: var(--radius-small);
    color: var(--text-secondary);
    font-size: 0.88rem;
  }
  .graph-toolbar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    min-width: 0;
  }
  .graph-toolbar .tab {
    min-width: 44px;
  }
  .graph-toolbar .tab[aria-pressed='true'] {
    border-color: var(--accent);
    background: var(--surface-selected);
    color: var(--accent);
    font-weight: 700;
  }
  .graph-actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.4rem;
    min-width: 0;
  }
  .graph-action {
    min-width: 44px;
    min-height: 44px;
    padding: 0.45rem 0.7rem;
    font-size: 0.82rem;
  }
  .zoom-readout {
    padding: 0 0.25rem;
    color: var(--text-secondary);
    font-size: 0.78rem;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .graph-body {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 1rem;
    min-width: 0;
  }
  @media (min-width: 64rem) {
    .graph-body {
      grid-template-columns: minmax(0, 1fr) minmax(15rem, 19rem);
      align-items: start;
    }
  }
  .graph-stage {
    min-width: 0;
  }
  .graph-canvas-wrap[hidden],
  .graph-list[hidden] {
    display: none;
  }
  .graph-canvas {
    width: 100%;
    height: clamp(18rem, 46vh, 30rem);
    border: 1px solid var(--border);
    border-radius: var(--radius-panel);
    background: var(--surface);
    overflow: hidden;
  }
  .graph-list {
    display: grid;
    gap: 1rem;
    max-height: clamp(18rem, 46vh, 30rem);
    overflow-y: auto;
    min-width: 0;
    padding: 0.6rem 0.65rem;
    border: 1px solid var(--border);
    border-radius: var(--radius-panel);
    background: var(--surface);
  }
  .graph-group {
    display: grid;
    gap: 0.45rem;
    min-width: 0;
  }
  .graph-group h3 {
    margin: 0;
    font-size: 0.82rem;
    font-weight: 700;
    color: var(--text);
  }
  .graph-group-empty {
    margin: 0;
    color: var(--text-secondary);
    font-size: 0.82rem;
  }
  .graph-rows {
    display: grid;
    gap: 0.4rem;
    min-width: 0;
  }
  .graph-row {
    display: grid;
    gap: 0.2rem;
    width: 100%;
    min-width: 0;
    min-height: 44px;
    padding: 0.55rem 0.65rem;
    border: 1px solid var(--border);
    border-left: 3px solid transparent;
    border-radius: var(--radius-small);
    background: var(--surface-raised);
    color: var(--text);
    font: inherit;
    font-size: 0.85rem;
    line-height: 1.4;
    text-align: left;
    cursor: pointer;
    overflow-wrap: anywhere;
    transition:
      background-color var(--motion-quick),
      border-color var(--motion-quick);
  }
  .graph-row:hover {
    background: var(--surface-selected);
  }
  .graph-row[aria-pressed='true'] {
    border-color: var(--border-strong);
    border-left-color: var(--accent);
    background: var(--surface-selected);
  }
  .graph-row:focus-visible {
    outline: 2px solid var(--focus);
    outline-offset: 2px;
  }
  .graph-row-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.35rem;
    min-width: 0;
  }
  .graph-row-title {
    font-weight: 650;
    overflow-wrap: anywhere;
  }
  .graph-row-meta {
    color: var(--text-secondary);
    font-size: 0.76rem;
    overflow-wrap: anywhere;
  }
  .graph-row-text {
    overflow-wrap: anywhere;
    white-space: pre-wrap;
  }
  .graph-detail {
    display: grid;
    gap: 0.6rem;
    align-content: start;
    min-width: 0;
    padding: 0.9rem 1rem;
  }
  .detail-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 0.4rem;
    min-width: 0;
  }
  .detail-badges {
    display: flex;
    flex-wrap: wrap;
    gap: 0.35rem;
  }
  .clear-selection {
    min-width: 44px;
    min-height: 44px;
    padding: 0.45rem 0.7rem;
    font-size: 0.8rem;
  }
  .detail-title {
    margin: 0;
    font-size: 1.02rem;
    font-weight: 650;
    line-height: 1.35;
    overflow-wrap: anywhere;
  }
  .detail-note,
  .graph-hint {
    margin: 0;
    color: var(--text-secondary);
    font-size: 0.82rem;
    overflow-wrap: anywhere;
  }
  .detail-list {
    display: grid;
    gap: 0.55rem;
    margin: 0;
    min-width: 0;
  }
  .detail-row {
    display: grid;
    gap: 0.15rem;
    min-width: 0;
    padding-top: 0.55rem;
    border-top: 1px solid var(--border);
  }
  .detail-row:first-child {
    padding-top: 0;
    border-top: none;
  }
  .detail-row dt {
    color: var(--text-secondary);
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
  }
  .detail-row dd {
    margin: 0;
    min-width: 0;
    font-size: 0.86rem;
    overflow-wrap: anywhere;
  }
  .detail-row dd p {
    margin: 0 0 0.45rem;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
  .detail-row dd p:last-child {
    margin-bottom: 0;
  }
  .source-list {
    display: grid;
    gap: 0.45rem;
    margin: 0;
    padding: 0;
    list-style: none;
    min-width: 0;
  }
  .source-list li {
    display: grid;
    gap: 0.1rem;
    min-width: 0;
  }
  .source-list a,
  .source-list span {
    overflow-wrap: anywhere;
  }
  .source-publisher {
    color: var(--text-secondary);
    font-size: 0.76rem;
  }
</style>
