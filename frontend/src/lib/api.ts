import type {
  AgUiEvent,
  AuditEntry,
  CapabilityGroup,
  Checkpoint,
  CitationStyle,
  CommandEnvelope,
  CommandResult,
  DafpusBuildResult,
  PendingApproval,
  PermissionMode,
  WorkspaceState,
} from "../types/domain";

export interface ApiClientConfig {
  baseUrl?: string;
  userId: string;
}

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export class ThesisApiClient {
  private readonly baseUrl: string;
  private readonly userId: string;

  constructor(config: ApiClientConfig) {
    this.baseUrl = (config.baseUrl ?? "").replace(/\/+$/, "");
    this.userId = config.userId;
  }

  private headers(extra?: Record<string, string>): Record<string, string> {
    return {
      "X-User-Id": this.userId,
      ...extra,
    };
  }

  private async requestJson<T>(path: string, init?: RequestInit): Promise<T> {
    const resp = await fetch(`${this.baseUrl}${path}`, {
      ...init,
      headers: {
        ...this.headers(),
        ...(init?.headers as Record<string, string> | undefined),
      },
    });
    if (!resp.ok) {
      let detail = `Request failed with HTTP ${resp.status}`;
      try {
        const body = (await resp.json()) as { detail?: string };
        if (body.detail) detail = body.detail;
      } catch {
        // Ignore non-JSON error body
      }
      throw new ApiError(resp.status, detail);
    }
    return (await resp.json()) as T;
  }

  listWorkspaces(): Promise<WorkspaceState[]> {
    return this.requestJson<WorkspaceState[]>("/api/v1/workspaces");
  }

  createWorkspace(params: {
    title: string;
    permission_mode?: PermissionMode;
    citation_style?: CitationStyle;
  }): Promise<WorkspaceState> {
    return this.requestJson<WorkspaceState>("/api/v1/workspaces", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params),
    });
  }

  getWorkspace(workspaceId: string): Promise<WorkspaceState> {
    return this.requestJson<WorkspaceState>(`/api/v1/workspaces/${workspaceId}`);
  }

  updatePermissionMode(
    workspaceId: string,
    permissionMode: PermissionMode,
  ): Promise<WorkspaceState> {
    return this.requestJson<WorkspaceState>(
      `/api/v1/workspaces/${workspaceId}/permission-mode`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ permission_mode: permissionMode }),
      },
    );
  }

  executeCommand(
    workspaceId: string,
    params: {
      command: string;
      group: CapabilityGroup;
      declaredMode: PermissionMode;
      payload?: Record<string, unknown>;
      rationale?: string;
      sessionId?: string;
    },
  ): Promise<CommandResult> {
    const envelope: CommandEnvelope = {
      command_id: `cmd_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`,
      workspace_id: workspaceId,
      actor: "human",
      session_id: params.sessionId ?? "ide_web",
      declared_mode: params.declaredMode,
      declared_groups: [params.group],
      command: params.command,
      payload: params.payload ?? {},
      rationale: params.rationale ?? params.command,
    };
    return this.requestJson<CommandResult>(`/api/v1/workspaces/${workspaceId}/commands`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(envelope),
    });
  }

  listApprovals(workspaceId: string): Promise<PendingApproval[]> {
    return this.requestJson<PendingApproval[]>(`/api/v1/workspaces/${workspaceId}/approvals`);
  }

  resolveApproval(
    workspaceId: string,
    approvalId: string,
    approve: boolean,
  ): Promise<CommandResult> {
    return this.requestJson<CommandResult>(
      `/api/v1/workspaces/${workspaceId}/approvals/${approvalId}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ approve }),
      },
    );
  }

  listCheckpoints(workspaceId: string): Promise<Checkpoint[]> {
    return this.requestJson<Checkpoint[]>(`/api/v1/workspaces/${workspaceId}/checkpoints`);
  }

  undoCheckpoint(workspaceId: string, checkpointId: string): Promise<WorkspaceState> {
    return this.requestJson<WorkspaceState>(
      `/api/v1/workspaces/${workspaceId}/checkpoints/${checkpointId}/undo`,
      { method: "POST" },
    );
  }

  listAudit(workspaceId: string): Promise<AuditEntry[]> {
    return this.requestJson<AuditEntry[]>(`/api/v1/workspaces/${workspaceId}/audit`);
  }

  getDafpus(workspaceId: string, style?: CitationStyle): Promise<DafpusBuildResult> {
    const query = style ? `?style=${encodeURIComponent(style)}` : "";
    return this.requestJson<DafpusBuildResult>(`/api/v1/workspaces/${workspaceId}/dafpus${query}`);
  }

  async downloadExportZip(workspaceId: string, style?: CitationStyle): Promise<Blob> {
    const query = style ? `?style=${encodeURIComponent(style)}` : "";
    const resp = await fetch(
      `${this.baseUrl}/api/v1/workspaces/${workspaceId}/export.zip${query}`,
      { headers: this.headers() },
    );
    if (!resp.ok) {
      throw new ApiError(resp.status, `Export failed with HTTP ${resp.status}`);
    }
    return resp.blob();
  }

  /**
   * Stream AG-UI Server-Sent Events using fetch() + ReadableStream so X-User-Id stays
   * strictly in HTTP headers (never leaked in query strings).
   */
  subscribeEvents(
    workspaceId: string,
    onEvent: (event: AgUiEvent) => void,
    onStatus?: (status: "connected" | "disconnected") => void,
  ): () => void {
    const controller = new AbortController();

    const run = async (): Promise<void> => {
      try {
        const resp = await fetch(`${this.baseUrl}/api/v1/workspaces/${workspaceId}/events`, {
          headers: this.headers({ Accept: "text/event-stream" }),
          signal: controller.signal,
        });
        if (!resp.ok || !resp.body) {
          onStatus?.("disconnected");
          return;
        }
        onStatus?.("connected");
        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });

          let splitIdx = buffer.indexOf("\n\n");
          while (splitIdx !== -1) {
            const rawBlock = buffer.slice(0, splitIdx);
            buffer = buffer.slice(splitIdx + 2);
            const dataLines = rawBlock
              .split("\n")
              .filter((line) => line.startsWith("data:"))
              .map((line) => line.slice(5).trim());
            if (dataLines.length > 0) {
              try {
                const parsed = JSON.parse(dataLines.join("\n")) as AgUiEvent;
                onEvent(parsed);
              } catch {
                // Ignore keepalive or malformed frame
              }
            }
            splitIdx = buffer.indexOf("\n\n");
          }
        }
      } catch {
        // Abort or transient disconnect
      } finally {
        if (!controller.signal.aborted) {
          onStatus?.("disconnected");
        }
      }
    };

    void run();
    return () => {
      controller.abort();
    };
  }
}
