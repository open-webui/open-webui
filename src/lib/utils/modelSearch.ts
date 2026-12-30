import Fuse from 'fuse.js';

const MODEL_SEARCH_KEYS = ['value', 'tags', 'modelName'];

export const createModelFuse = <T>(items: T[], threshold = 0.4) =>
	new Fuse(items, {
		keys: MODEL_SEARCH_KEYS,
		threshold,
		ignoreLocation: true
	});
