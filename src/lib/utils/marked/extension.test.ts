import { Marked } from 'marked';
import { describe, expect, it } from 'vitest';

import markedExtension from './extension';

describe('markedExtension media tags', () => {
	it('tokenizes single-line <audio> and <video> tags as block html tokens', () => {
		const instance = new Marked();
		instance.use(markedExtension());

		const audioTokens = instance.lexer('<audio>https://example.com/sound.mp3</audio>');
		expect(audioTokens).toHaveLength(1);
		expect(audioTokens[0].type).toBe('html');
		expect(audioTokens[0].text).toBe('<audio>https://example.com/sound.mp3</audio>');

		const videoTokens = instance.lexer('<video controls>https://example.com/clip.mp4</video>');
		expect(videoTokens).toHaveLength(1);
		expect(videoTokens[0].type).toBe('html');
		expect(videoTokens[0].text).toBe('<video controls>https://example.com/clip.mp4</video>');
	});
});
