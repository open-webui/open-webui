// ruby-extension.ts
// Keeps <ruby>base<rt>reading</rt></ruby> together as one inline token, so chat can render
// furigana instead of escaping each tag on its own.

const rubyRe = /^<ruby>([\s\S]*?)<\/ruby>/i;

export function rubyExtension() {
	return {
		name: 'ruby',
		level: 'inline' as const,
		start(src: string) {
			const index = src.search(/<ruby>/i);
			return index === -1 ? undefined : index;
		},
		tokenizer(src: string) {
			const match = rubyRe.exec(src);
			if (!match) return;
			// <rp> is only a fallback for browsers without ruby support; <rb> just wraps the base.
			const inner = match[1].replace(/<rp>[\s\S]*?<\/rp>/gi, '').replace(/<\/?rb>/gi, '');
			const parts = inner.split(/<rt>([\s\S]*?)<\/rt>/i);
			// Any other markup inside is left to the generic HTML path.
			if (parts.length < 3 || parts.some((part) => part.includes('<'))) return;
			const pairs = [];
			for (let i = 0; i < parts.length; i += 2) {
				if (parts[i] || parts[i + 1]) pairs.push({ base: parts[i], rt: parts[i + 1] ?? '' });
			}
			return { type: 'ruby', raw: match[0], pairs };
		},
		renderer(token: any) {
			return token.raw;
		}
	};
}
