import { getAccessToken } from '$lib/stores/session';
import {
	downloadFileBlob,
	getMachineFeatures,
	listFiles,
	resolveMachineTarget,
	type MachineTarget
} from '$lib/apis/machines';
import { watchMachineFiles } from '$lib/apis/machines/events';
import type { CanvasSource } from '$lib/apis/canvases';

export type FileLink = { id: string; source: CanvasSource };

const folderOf = (path: string) => path.replace(/[\\/][^\\/]*$/, '') || '/';
const nameOf = (path: string) => path.split(/[\\/]/).pop() ?? path;

/** Copies linked files from my machines again whenever they change there. */
export class FileLinks {
	private links: FileLink[] = [];
	private folders = new Map<string, { stop: () => void; target: MachineTarget; folder: string }>();
	private busy = new Map<string, Promise<void>>();
	private timers = new Map<string, ReturnType<typeof setTimeout>>();
	private closed = false;

	constructor(
		private readonly onChange: (link: FileLink, blob: Blob, version: string) => Promise<void>
	) {}

	/** Watch the folders of these links, and only those. */
	public watch(links: FileLink[], machines: any[]) {
		this.links = links;
		const wanted = new Map(
			links.map(({ source }) => [
				`${source.machine}\n${folderOf(source.path)}`,
				{ machine: source.machine, folder: folderOf(source.path) }
			])
		);
		for (const [key, { stop }] of this.folders) {
			if (wanted.has(key)) continue;
			stop();
			this.folders.delete(key);
		}
		for (const [key, { machine, folder }] of wanted) {
			if (this.folders.has(key)) continue;
			const target = resolveMachineTarget(machine, machines, getAccessToken());
			if (!target) continue;
			const entry = { stop: () => {}, target, folder };
			this.folders.set(key, entry);
			void getMachineFeatures(target).then(({ events }) => {
				if (this.closed || this.folders.get(key) !== entry) return;
				// A machine that doesn't report changes is looked at once.
				if (events)
					entry.stop = watchMachineFiles(
						target,
						folder,
						() => this.soon(key),
						() => {}
					);
				else this.soon(key);
			});
		}
	}

	// A program saves a file in several steps, so look once it is quiet, and one look at a time.
	private soon(key: string) {
		clearTimeout(this.timers.get(key));
		this.timers.set(
			key,
			setTimeout(() => {
				const next = (this.busy.get(key) ?? Promise.resolve())
					.then(() => this.refresh(key))
					.catch(console.error);
				this.busy.set(key, next);
			}, 700)
		);
	}

	private async refresh(key: string) {
		const watched = this.folders.get(key);
		if (!watched || this.closed) return;
		const entries = (await listFiles(watched.target, watched.folder))?.entries ?? [];
		for (const link of this.links) {
			if (`${link.source.machine}\n${folderOf(link.source.path)}` !== key) continue;
			const entry = entries.find(({ name }) => name === nameOf(link.source.path));
			if (!entry || entry.modified === undefined) continue;
			const version = `${entry.modified}:${entry.size}`;
			if (version === link.source.version) continue;
			const file = await downloadFileBlob(watched.target, link.source.path);
			if (file && !this.closed) await this.onChange(link, file.blob, version);
		}
	}

	public close() {
		this.closed = true;
		for (const { stop } of this.folders.values()) stop();
		for (const timer of this.timers.values()) clearTimeout(timer);
		this.folders.clear();
	}
}
