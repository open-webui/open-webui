import { describe, expect, it } from 'vitest';
import { createModelFuse } from './modelSearch';

describe('createModelFuse', () => {
	const longModel = {
		value: 'Tarun.Fireworks/accounts/fireworks/models/drex',
		modelName: 'Tarun.Fireworks/accounts/fireworks/models/drex',
		tags: 'fireworks reasoning'
	};
	const shortModel = {
		value: 'short/models/drex',
		modelName: 'short/models/drex',
		tags: 'local'
	};

	it('matches terms at the end of long model identifiers', () => {
		const fuse = createModelFuse([longModel, shortModel]);
		const results = fuse.search('drex').map((result) => result.item);

		expect(results).toHaveLength(2);
		expect(results).toEqual(expect.arrayContaining([longModel, shortModel]));
	});

	it('still matches display names and tags', () => {
		const namedModel = {
			...longModel,
			modelName: 'Drex Assistant'
		};
		const fuse = createModelFuse([namedModel, shortModel]);

		expect(fuse.search('Assistant').map((result) => result.item)).toEqual([namedModel]);
		expect(fuse.search('reasoning').map((result) => result.item)).toEqual([namedModel]);
	});

	it('does not return unrelated models', () => {
		const fuse = createModelFuse([longModel, shortModel]);

		expect(fuse.search('zzzz')).toEqual([]);
	});
});
