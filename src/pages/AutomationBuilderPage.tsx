import { useCallback, useEffect, useState } from 'react';
import {
  addEdge,
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  useEdgesState,
  useNodesState,
  type Connection,
  type Edge,
  type Node,
} from '@xyflow/react';
import { CheckCircle2, Play, Save } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore, mapApiWorkflow } from '../stores/useAppStore';
import { extractApiError, newspilotApi } from '../services/api';

const INITIAL_NODES: Node[] = [
  { id: 'n1', position: { x: 40, y: 80 }, data: { label: 'Schedule Trigger (06:00 IST)' }, type: 'input' },
  { id: 'n2', position: { x: 260, y: 80 }, data: { label: 'Fetch RSS & Official Feeds' } },
  { id: 'n3', position: { x: 490, y: 80 }, data: { label: 'Deduplicate & Verify Sources' } },
  { id: 'n4', position: { x: 490, y: 190 }, data: { label: 'Rank Top 10 Headlines' } },
  { id: 'n5', position: { x: 260, y: 190 }, data: { label: 'Gemini Summary (EN / TA / HI)' } },
  { id: 'n6', position: { x: 40, y: 190 }, data: { label: 'Render Graphics & Reel' } },
  { id: 'n7', position: { x: 260, y: 300 }, data: { label: 'Human Approval Gate' } },
  { id: 'n8', position: { x: 490, y: 300 }, data: { label: 'Instagram Graph Publish' }, type: 'output' },
];

const INITIAL_EDGES: Edge[] = [
  { id: 'e1-2', source: 'n1', target: 'n2', animated: true },
  { id: 'e2-3', source: 'n2', target: 'n3' },
  { id: 'e3-4', source: 'n3', target: 'n4' },
  { id: 'e4-5', source: 'n4', target: 'n5' },
  { id: 'e5-6', source: 'n5', target: 'n6' },
  { id: 'e6-7', source: 'n6', target: 'n7' },
  { id: 'e7-8', source: 'n7', target: 'n8' },
];

function hasCycle(nodes: Node[], edges: Edge[]): boolean {
  const adj = new Map<string, string[]>();
  nodes.forEach((n) => adj.set(n.id, []));
  edges.forEach((e) => adj.get(e.source)?.push(e.target));
  const visiting = new Set<string>();
  const visited = new Set<string>();
  const dfs = (id: string): boolean => {
    if (visiting.has(id)) return true;
    if (visited.has(id)) return false;
    visiting.add(id);
    for (const next of adj.get(id) ?? []) {
      if (dfs(next)) return true;
    }
    visiting.delete(id);
    visited.add(id);
    return false;
  };
  return nodes.some((n) => dfs(n.id));
}

export function AutomationBuilderPage() {
  const { scheduleSlots, toggleScheduleSlot, workflows, upsertWorkflow, backendConnected, isDemoMode } = useAppStore();
  const activeWorkflow = workflows[0];

  const [nodes, setNodes, onNodesChange] = useNodesState<Node>(
    activeWorkflow && activeWorkflow.nodesJson.length > 0 ? (activeWorkflow.nodesJson as Node[]) : INITIAL_NODES
  );
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>(
    activeWorkflow && activeWorkflow.edgesJson.length > 0 ? (activeWorkflow.edgesJson as Edge[]) : INITIAL_EDGES
  );
  const [validationMsg, setValidationMsg] = useState<string>('Graph valid (acyclic DAG).');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (activeWorkflow && activeWorkflow.nodesJson.length > 0) {
      setNodes(activeWorkflow.nodesJson as Node[]);
      setEdges(activeWorkflow.edgesJson as Edge[]);
    }
  }, [activeWorkflow, setNodes, setEdges]);

  const onConnect = useCallback(
    (connection: Connection) => {
      setEdges((eds) => addEdge(connection, eds));
    },
    [setEdges]
  );

  const handleValidate = () => {
    if (hasCycle(nodes, edges)) {
      setValidationMsg('Cyclic dependency detected — remove circular edge before saving.');
      toast.error('Cyclic workflow detected.');
      return false;
    }
    setValidationMsg('Graph valid (acyclic DAG).');
    toast.success('Workflow DAG validated.');
    return true;
  };

  const handleSaveWorkflow = async () => {
    if (!handleValidate()) return;
    if (isDemoMode) {
      toast.message('Workflow changes are local only in Demo Mode.');
      return;
    }
    setBusy(true);
    try {
      const payload = {
        name: activeWorkflow?.name || 'Daily News Pipeline',
        description: activeWorkflow?.description || 'Primary daily autonomous publishing workflow.',
        cron_expression_ist: activeWorkflow?.cronExpressionIst || '0 6 * * *',
        enabled: activeWorkflow?.enabled ?? true,
        nodes_json: nodes,
        edges_json: edges,
      };
      const resp = activeWorkflow
        ? await newspilotApi.automation.updateWorkflow(activeWorkflow.id, payload)
        : await newspilotApi.automation.createWorkflow(payload);
      upsertWorkflow(mapApiWorkflow(resp.data as Record<string, unknown>));
      toast.success('Workflow DAG saved to database.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to save workflow.').message);
    } finally {
      setBusy(false);
    }
  };

  const handleRunWorkflow = async () => {
    if (isDemoMode) {
      toast.info('Running workflows requires signing in to Django.');
      return;
    }
    if (!activeWorkflow) {
      toast.error('Save the workflow first before running.');
      return;
    }
    setBusy(true);
    try {
      const resp = await newspilotApi.automation.runWorkflow(activeWorkflow.id);
      toast.success(`Workflow run queued (${resp.data?.status || 'queued'}).`);
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to queue workflow run.').message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight">Automation Workflow Builder</h1>
          <p className="text-sm text-slate-500 mt-1">
            Visual DAG pipeline executed by Django and database-locked workers.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={handleValidate}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] text-xs font-medium"
          >
            <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500" />
            <span>Validate DAG</span>
          </button>
          <button
            disabled={busy || isDemoMode}
            onClick={() => void handleSaveWorkflow()}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] text-xs font-medium disabled:opacity-45"
          >
            <Save className="w-3.5 h-3.5" />
            <span>{busy ? 'Saving…' : 'Save workflow'}</span>
          </button>
          <button
            disabled={!backendConnected || isDemoMode || busy}
            onClick={() => void handleRunWorkflow()}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold disabled:opacity-45 disabled:cursor-not-allowed"
          >
            <Play className="w-3.5 h-3.5" />
            <span>{isDemoMode ? 'Run disabled (Demo)' : 'Run workflow'}</span>
          </button>
        </div>
      </div>

      <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] overflow-hidden bg-white dark:bg-[#090D16] h-[440px]">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onConnect={onConnect}
          fitView
        >
          <Background gap={18} size={1} />
          <Controls />
          <MiniMap />
        </ReactFlow>
      </div>
      <p className="text-xs text-slate-500">
        {validationMsg}
        {activeWorkflow ? ` · Saved workflow: ${activeWorkflow.name}` : ' · Unsaved draft (click Save workflow to persist)'}
      </p>

      {/* Editable Daily IST Schedule Table */}
      <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6">
        <h2 className="font-display font-semibold text-base mb-4">Daily schedule (Asia/Kolkata)</h2>
        <div className="divide-y divide-slate-100 dark:divide-[#1F2A40]">
          {scheduleSlots.map((slot) => (
            <div key={slot.id} className="py-3 flex items-center justify-between gap-4">
              <div>
                <p className="text-sm font-medium">
                  <span className="font-mono text-xs text-[#3B82F6] mr-3 tabular-nums">{slot.timeIst}</span>
                  {slot.task}
                </p>
                <p className="text-xs text-slate-500 mt-0.5">{slot.agent}</p>
              </div>
              <button
                onClick={() => toggleScheduleSlot(slot.id)}
                className={`px-3 py-1.5 rounded-md text-xs font-medium whitespace-nowrap ${
                  slot.enabled
                    ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400'
                    : 'bg-slate-200 dark:bg-[#151E30] text-slate-500'
                }`}
              >
                {slot.enabled ? 'Enabled' : 'Disabled'}
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
