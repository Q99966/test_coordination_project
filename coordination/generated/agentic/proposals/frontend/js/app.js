const API_URL = '/api/notes';
const notesList = document.getElementById('notes-list');
const emptyState = document.getElementById('empty-state');
const addNoteBtn = document.getElementById('add-note-btn');
const refreshNotesBtn = document.getElementById('refresh-notes-btn');
const titleInput = document.getElementById('note-title');
const contentInput = document.getElementById('note-content');
const feedbackEl = document.getElementById('feedback');
let notes = [];

document.addEventListener('DOMContentLoaded', loadNotes);
addNoteBtn.addEventListener('click', submitNote);
refreshNotesBtn.addEventListener('click', loadNotes);

function showFeedback(message, isError = false) {
  feedbackEl.textContent = message;
  feedbackEl.className = `feedback ${isError ? 'error' : 'success'}`;
  setTimeout(() => {
    feedbackEl.style.display = 'none';
    feedbackEl.className = 'feedback';
  }, 4000);
}

async function loadNotes() {
  try {
    refreshNotesBtn.disabled = true;
    refreshNotesBtn.textContent = 'Refreshing...';
    
    const response = await fetch(API_URL);
    if (!response.ok) throw new Error('Failed to load notes');
    notes = await response.json();
    renderNotes();
  } catch (error) {
    showFeedback('Could not load notes. ' + error.message, true);
    renderNotes(); 
  } finally {
    refreshNotesBtn.disabled = false;
    refreshNotesBtn.textContent = 'Refresh List';
  }
}

async function submitNote() {
  const title = titleInput.value.trim();
  const content = contentInput.value.trim();

  if (!title || !content) {
    showFeedback('Please fill in both title and content.', true);
    return;
  }

  try {
    addNoteBtn.disabled = true;
    addNoteBtn.textContent = 'Saving...';

    const response = await fetch(API_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, content })
    });

    if (!response.ok) throw new Error('Failed to save note');
    
    const newNote = await response.json();
    notes.unshift(newNote);
    renderNotes();
    
    titleInput.value = '';
    contentInput.value = '';
    showFeedback('Note saved successfully!');
  } catch (error) {
    showFeedback('Error saving note: ' + error.message, true);
  } finally {
    addNoteBtn.disabled = false;
    addNoteBtn.textContent = 'Add Note';
  }
}

async function deleteNote(id) {
  try {
    const response = await fetch(`${API_URL}/${id}`, {
      method: 'DELETE'
    });
    if (!response.ok) throw new Error('Failed to delete note');
    
    notes = notes.filter(n => n.id !== id);
    renderNotes();
    showFeedback('Note deleted!');
  } catch (error) {
    showFeedback('Error deleting note: ' + error.message, true);
  }
}

function renderNotes() {
  notesList.innerHTML = '';
  
  if (!notes || notes.length === 0) {
    notesList.appendChild(emptyState);
    emptyState.style.display = 'block';
    return;
  }
  
  emptyState.style.display = 'none';
  
  notes.forEach(note => {
    const noteCard = document.createElement('div');
    noteCard.className = 'note-card';

    const titleEl = document.createElement('h3');
    titleEl.textContent = note.title;

    const contentEl = document.createElement('p');
    contentEl.textContent = note.content;

    const deleteBtn = document.createElement('button');
    deleteBtn.textContent = 'Delete';
    deleteBtn.className = 'danger';
    deleteBtn.addEventListener('click', () => deleteNote(note.id));

    noteCard.appendChild(titleEl);
    noteCard.appendChild(contentEl);
    noteCard.appendChild(deleteBtn);

    notesList.appendChild(noteCard);
  });
}