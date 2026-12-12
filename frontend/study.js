// All results and answer keys come from the saved package. Rendering uses text nodes only.
export function studyMaterials(node, icon) {
  const byId = (id) => document.getElementById(id);

  function equations(steps) {
    return steps.map((step) => {
      const item = node('li', '', 'equation');
      item.append(node('span', step.title, 'equation-title'));
      if (step.explanation) item.append(node('p', step.explanation, 'step-note'));
      item.append(
        node('span', step.formula, 'equation-formula'),
        node('span', step.substitution, 'equation-sub'),
        node('span', step.display ?? step.value.toLocaleString('es-MX', { maximumFractionDigits: 2 }) + ' ' + step.unit, 'equation-value'),
      );
      return item;
    });
  }

  function answers(solution) {
    const results = node('dl', '', 'provenance');
    for (const step of solution.steps.filter((s) => Object.hasOwn(solution.answers, s.id))) {
      const row = node('div');
      row.append(node('dt', step.title), node('dd', step.display));
      results.append(row);
    }
    return results;
  }

  function reveal(label, ...children) {
    const box = node('details', '', 'disclosure');
    const summary = node('summary', label);
    const arrow = icon('down');
    arrow.classList.add('chevron');
    summary.append(arrow);
    box.append(summary, ...children);
    return box;
  }

  function exercise({ statement, solution }, i) {
    const block = node('article', '', 'study-block');
    const list = node('ol', '', 'equations');
    list.append(...equations(solution.steps));
    block.append(node('h3', 'Ejercicio ' + (i + 1), 'sub-title'), node('p', statement),
      reveal('Ver solución del ejercicio ' + (i + 1), list, node('h4', 'Respuesta final', 'sub-title'), answers(solution)));
    return block;
  }

  function renderQuiz(questions) {
    const form = byId('quiz');
    const feedback = [];
    const groups = questions.map((question, i) => {
      const group = node('fieldset', '', 'quiz-group');
      const legend = node('legend');
      legend.append(node('span', 'Pregunta ' + (i + 1) + ' · Nivel ' + question.difficulty, 'block-label'),
        node('span', question.prompt));
      group.append(legend);
      question.options.forEach((option, j) => {
        const label = node('label');
        const input = node('input');
        input.type = 'radio';
        input.name = 'question-' + i;
        input.value = String(j);
        input.required = true;
        label.append(input, node('span', option));
        group.append(label);
      });
      const review = node('div', '', 'quiz-feedback');
      review.hidden = true;
      feedback.push(review);
      group.append(review);
      return group;
    });
    const action = node('button', 'Comprobar respuestas', 'button primary');
    action.type = 'submit';
    const score = node('p', '', 'sub-title');
    score.tabIndex = -1;
    score.setAttribute('role', 'status');
    form.replaceChildren(score, ...groups, action);
    form.onsubmit = (event) => {
      event.preventDefault();
      if (groups[0].disabled) {
        form.reset();
        groups.forEach((group, i) => {
          group.disabled = false;
          feedback[i].hidden = true;
        });
        score.textContent = '';
        action.textContent = 'Comprobar respuestas';
        groups[0].querySelector('input').focus();
        return;
      }
      const selections = new FormData(form);
      let total = 0;
      questions.forEach(({ options, correct_index: key, explanation }, i) => {
        const correct = selections.get('question-' + i) === String(key);
        if (correct) total++;
        groups[i].disabled = true;
        feedback[i].replaceChildren(node('strong', correct ? 'Correcto' : 'Respuesta correcta'),
          node('p', options[key]), node('p', explanation));
        feedback[i].dataset.correct = String(correct);
        feedback[i].hidden = false;
      });
      score.textContent = 'Aciertos · ' + total + ' de ' + questions.length;
      action.textContent = 'Volver a practicar';
      score.focus();
      score.scrollIntoView({ block: 'start' });
    };
  }

  function render(pack) {
    const theory = byId('theory');
    const final = byId('final-answers');
    theory.hidden = final.hidden = !pack;
    if (!pack) return;
    if (pack.version === 3) {
      final.hidden = true;
      theory.replaceChildren(node('h3', pack.topic, 'sub-title'), node('p', pack.summary, 'script-text'),
        node('p', 'Explicación y respuestas propuestas por IA. Revísalas antes de usarlas.', 'field-help'));
      for (const key of ['practice', 'flashcards']) {
        const cards = key === 'practice' ? pack.exercises : pack.flashcards;
        byId(key).replaceChildren(...cards.map(card => reveal(card.question, node('p', card.answer, 'script-text'))));
      }
      renderQuiz(pack.quiz);
      return;
    }
    final.replaceChildren(node('h3', 'Resultados solicitados', 'sub-title'), answers(pack.solution),
      node('p', pack.solution.exact ? 'Cálculo exacto con fracciones y expresiones simbólicas.' :
        'Se conservan los decimales durante el cálculo. Los valores que ves están redondeados.', 'field-help'));
    const glossary = node('dl', '', 'provenance');
    for (const [symbol, meaning] of Object.entries(pack.theory.variables)) {
      const row = node('div');
      row.append(node('dt', symbol), node('dd', meaning));
      glossary.append(row);
    }
    const laws = node('ul', '', 'mini-equations');
    for (const [title, formula] of Object.entries(pack.theory.equations)) {
      const row = node('li');
      row.append(node('span', title), node('b', formula));
      laws.append(row);
    }
    const assumptions = node('ul', '', 'assumptions');
    assumptions.append(...pack.theory.assumptions.map((line) => node('li', line)));
    theory.replaceChildren(node('h3', pack.topic || 'Por qué la trayectoria es una parábola', 'sub-title'),
      node('p', pack.theory.overview, 'script-text'), laws, reveal('Variables e hipótesis', glossary, assumptions));
    if (pack.summary) theory.append(node('h3', 'En pocas palabras', 'sub-title'), node('p', pack.summary, 'script-text'));
    byId('practice').replaceChildren(...pack.exercises.map(exercise));
    byId('flashcards').replaceChildren(...pack.flashcards.map((card) =>
      reveal(card.question, node('p', card.answer, 'script-text'))));
    renderQuiz(pack.quiz);
  }

  return { equations, render };
}
