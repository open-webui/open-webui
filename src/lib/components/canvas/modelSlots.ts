// A browser keeps about 16 WebGL scenes on a page and silently drops the oldest beyond that. So only this many 3D
// models run at once; the others show a picture of themselves until they are used.
const MAX_LIVE = 8;

type Slot = { show: (live: boolean) => void; ready: boolean; using: boolean };
const live = new Map<string, Slot>();
const waiting = new Map<string, Slot>();

const fill = () => {
	for (const [id, slot] of [...waiting]) {
		if (live.size >= MAX_LIVE) {
			// One that is still loading has no picture to leave behind.
			const oldest = [...live].find(([, { ready, using }]) => ready && !using);
			if (!oldest) return;
			live.delete(oldest[0]);
			oldest[1].show(false);
		}
		waiting.delete(id);
		live.set(id, slot);
		slot.show(true);
	}
};

export const modelSlots = {
	/** Run this model once there is room; `show` says when it runs and when it has to stop. */
	request(id: string, show: Slot['show'], using = false) {
		const running = live.get(id);
		if (running) {
			running.using = using;
			return;
		}
		const others = [...waiting].filter(([other]) => other !== id);
		waiting.clear();
		const slot = { show, ready: false, using };
		for (const [other, entry] of using
			? [[id, slot] as const, ...others]
			: [...others, [id, slot] as const])
			waiting.set(other, entry);
		fill();
	},
	ready(id: string) {
		const slot = live.get(id);
		if (slot) slot.ready = true;
		fill();
	},
	release(id: string) {
		waiting.delete(id);
		if (live.delete(id)) fill();
	}
};
