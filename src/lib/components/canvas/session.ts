import * as Y from 'yjs';
import type { Socket } from 'socket.io-client';

import type { CanvasData } from '$lib/apis/canvases';

const MAPS = ['nodes', 'edges', 'selection'] as const;

const isEmptyState = (state: Uint8Array) => state.length === 2 && state[0] === 0 && state[1] === 0;

// One canvas's live document over the same socket events notes use (ydoc:document:*).
// The first to open it seeds it from the saved canvas; the server keeps the first seed.
export class CanvasSession {
	public readonly doc = new Y.Doc();
	public readonly nodes = this.doc.getMap<any>('nodes');
	public readonly edges = this.doc.getMap<any>('edges');
	public readonly selection = this.doc.getMap<any>('selection');
	public synced = false;

	private readonly documentId: string;
	private listeners: Array<[string, (...args: any[]) => void]> = [];

	constructor(
		canvasId: string,
		private readonly socket: Socket,
		private readonly user: { id: string; name: string },
		private readonly saved: CanvasData | null,
		private readonly onSynced: () => void
	) {
		this.documentId = `canvas:${canvasId}`;
		this.listen('ydoc:document:state', (data) => {
			if (data.document_id !== this.documentId) return;
			const state = new Uint8Array(data.state ?? []);
			if (isEmptyState(state)) {
				this.seed(data.content ?? this.saved);
				return;
			}
			Y.applyUpdate(this.doc, state, 'server');
			// Edits made while disconnected go back up; Yjs drops what the server already has.
			if (this.nodes.size || this.edges.size) this.send(Y.encodeStateAsUpdate(this.doc));
			this.markSynced();
		});
		this.listen('ydoc:document:update', (data) => {
			if (data.document_id !== this.documentId || data.socket_id === this.socket.id) return;
			Y.applyUpdate(this.doc, new Uint8Array(data.update), 'server');
		});
		this.listen('connect', () => this.join());
		this.listen('disconnect', () => (this.synced = false));

		this.doc.on('update', (update: Uint8Array, origin: unknown) => {
			if (origin !== 'server' && this.synced) this.send(update);
		});

		if (socket.connected) this.join();
	}

	private listen(event: string, handler: (...args: any[]) => void) {
		this.listeners.push([event, handler]);
		this.socket.on(event, handler);
	}

	private join() {
		this.socket.emit('ydoc:document:join', {
			document_id: this.documentId,
			user_id: this.user.id,
			user_name: this.user.name
		});
	}

	private markSynced() {
		this.synced = true;
		this.onSynced();
	}

	private seed(content: Partial<CanvasData> | null) {
		const seed = new Y.Doc();
		seed.transact(() => {
			for (const key of MAPS) {
				const map = seed.getMap(key);
				for (const [id, value] of Object.entries(content?.[key] ?? {})) map.set(id, value);
			}
		});
		const update = Array.from(Y.encodeStateAsUpdate(seed));
		seed.destroy();
		this.socket.emit(
			'ydoc:document:update',
			{ document_id: this.documentId, update, initialize: true },
			(state: number[] | null) => {
				if (state) Y.applyUpdate(this.doc, new Uint8Array(state), 'server');
				this.markSynced();
			}
		);
	}

	public snapshot(): CanvasData {
		return {
			nodes: this.nodes.toJSON(),
			edges: this.edges.toJSON(),
			selection: this.selection.toJSON()
		};
	}

	private send(update: Uint8Array) {
		if (!this.socket.connected) return;
		this.socket.emit('ydoc:document:update', {
			document_id: this.documentId,
			user_id: this.user.id,
			socket_id: this.socket.id,
			update: Array.from(update),
			// The server saves this snapshot after the edits settle.
			data: { content: this.snapshot() }
		});
	}

	public destroy() {
		for (const [event, handler] of this.listeners) this.socket.off(event, handler);
		this.listeners = [];
		if (this.socket.connected) {
			this.socket.emit('ydoc:document:leave', {
				document_id: this.documentId,
				user_id: this.user.id
			});
		}
		this.doc.destroy();
	}
}
