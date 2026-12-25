import { writable } from 'svelte/store';
import * as Y from 'yjs';
import type { Socket } from 'socket.io-client';

import type { CanvasData } from '$lib/apis/canvases';

export type CanvasPerson = { id: string; name: string };
type Point = { x: number; y: number };

const MAPS = ['nodes', 'edges', 'selection'] as const;

const isEmptyState = (state: Uint8Array) => state.length === 2 && state[0] === 0 && state[1] === 0;

// One canvas's live document over the same socket events notes use (ydoc:document:*).
export class CanvasSession {
	public readonly doc = new Y.Doc();
	public readonly nodes = this.doc.getMap<any>('nodes');
	public readonly edges = this.doc.getMap<any>('edges');
	public readonly selection = this.doc.getMap<any>('selection');
	public synced = false;
	// Who else has the canvas open, and where their pointers are on it, by user id.
	public readonly people = writable<CanvasPerson[]>([]);
	public readonly cursors = writable<Record<string, Point>>({});

	private readonly documentId: string;
	// My pointer's latest place, until it is sent; null once it leaves the canvas.
	private cursor: Point | null | undefined;
	private sendingCursor = false;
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
			const hadState = !isEmptyState(Y.encodeStateAsUpdate(this.doc));
			Y.applyUpdate(this.doc, state, 'server');
			// Edits made while disconnected go back up; Yjs drops what the server already has.
			if (hadState) this.send(Y.encodeStateAsUpdate(this.doc));
			this.markSynced();
		});
		this.listen('ydoc:document:update', (data) => {
			if (data.document_id !== this.documentId || data.socket_id === this.socket.id) return;
			// An edit no browser sent is a model's.
			Y.applyUpdate(
				this.doc,
				new Uint8Array(data.update),
				data.socket_id === null ? 'model' : 'server'
			);
		});
		this.listen('connect', () => this.join());
		this.listen('disconnect', () => {
			this.synced = false;
			this.sendingCursor = false;
			this.people.set([]);
			this.cursors.set({});
		});
		this.listen('events', (event) => {
			const { type, data } = event?.data ?? {};
			if (type !== 'canvas:presence' || data.canvas_id !== canvasId) return;
			const people = (data.users as CanvasPerson[]).filter((person) => person.id !== this.user.id);
			this.people.set(people);
			this.cursors.update((cursors) =>
				Object.fromEntries(
					Object.entries(cursors).filter(([id]) => people.some((person) => person.id === id))
				)
			);
		});
		this.listen('ydoc:awareness:update', (data) => {
			if (data.document_id !== this.documentId || data.user_id === this.user.id) return;
			this.cursors.update(({ [data.user_id]: _, ...cursors }) =>
				data.update ? { ...cursors, [data.user_id]: data.update } : cursors
			);
		});

		this.doc.on('update', (update: Uint8Array, origin: unknown) => {
			if (origin !== 'server' && origin !== 'model' && this.synced) this.send(update);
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
			(state: ArrayBuffer | null) => {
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

	public moveCursor(cursor: Point | null) {
		this.cursor = cursor;
		this.sendCursor();
	}

	// One at a time: the server's answer sends the latest place, so a slow connection skips the ones between.
	private sendCursor() {
		if (this.cursor === undefined || this.sendingCursor || !this.socket.connected) return;
		const update = this.cursor;
		this.cursor = undefined;
		this.sendingCursor = true;
		this.socket.emit('ydoc:awareness:update', { document_id: this.documentId, update }, () => {
			this.sendingCursor = false;
			this.sendCursor();
		});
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
