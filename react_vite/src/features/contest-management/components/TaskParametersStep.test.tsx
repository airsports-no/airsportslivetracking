import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import TaskParametersStep from './TaskParametersStep';

const render = (taskType: string) => renderToStaticMarkup(<TaskParametersStep taskType={taskType} value={{}} onChange={() => {}} />);

describe('TaskParametersStep', () => {
    it('stacks the ANR parameters as block-level rows in one column', () => {
        const html = render('anr_corridor');
        expect(html).toContain('Rounded corners');
        expect(html).toContain('Corridor width (NM)');
        expect(html).toContain('flex flex-col gap-4');
        // DaisyUI v5 `label` is inline-flex: a label with that class ran into the next field's label.
        expect(html).not.toMatch(/class="label /);
        expect(html).not.toContain('form-control');
    });

    it.each(['airsports', 'airsportchallenge'])('shows only rounded corners for %s', taskType => {
        const html = render(taskType);
        expect(html).toContain('Rounded corners');
        expect(html).not.toContain('Corridor width');
    });

    it('shows nothing for a type without parameters', () => {
        expect(render('poker')).not.toContain('<label');
    });
});
