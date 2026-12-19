from datetime import datetime

from psycopg2 import IntegrityError

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import EnsiasdCommon


@tagged('post_install', '-at_install', 'ensiasd')
class TestEnsiasdScolarite(EnsiasdCommon):

    # --- Notes -------------------------------------------------------------
    def test_final_grade_formula(self):
        note = self.env['ensiasd.note'].create({
            'student_id': self.student_sd.id, 'module_id': self.module_ml.id,
            'grade_cc': 12.5, 'grade_exam': 10.75})
        self.assertEqual(note.cc_state, 'graded')
        self.assertAlmostEqual(note.grade_final, 11.45)  # 0,4 x 12,5 + 0,6 x 10,75
        self.assertEqual(note.result, 'retake')
        note.grade_exam = 15
        self.assertAlmostEqual(note.grade_final, 14.0)
        self.assertEqual(note.result, 'validated')

    def test_absent_counts_zero_and_missing_is_pending(self):
        Note = self.env['ensiasd.note']
        absent = Note.create({'student_id': self.student_sd.id, 'module_id': self.module_ml.id,
                              'grade_cc': 15, 'exam_state': 'absent'})
        self.assertAlmostEqual(absent.grade_final, 6.0)
        missing = Note.create({'student_id': self.student_sd.id, 'module_id': self.module_erp.id,
                               'grade_cc': 15})
        self.assertEqual(missing.result, 'pending')

    def test_weighted_average(self):
        Note = self.env['ensiasd.note']
        Note.create({'student_id': self.student_sd.id, 'module_id': self.module_ml.id,
                     'grade_cc': 10, 'grade_exam': 10})   # 10 x coef 4
        Note.create({'student_id': self.student_sd.id, 'module_id': self.module_erp.id,
                     'grade_cc': 16, 'grade_exam': 16})   # 16 x coef 2
        self.assertAlmostEqual(self.student_sd.ensiasd_average, 12.0)

    def test_grade_out_of_range_rejected(self):
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'):
            self.env['ensiasd.note'].create({'student_id': self.student_sd.id, 'module_id': self.module_ml.id,
                                             'grade_cc': 110, 'grade_exam': 12})

    def test_duplicate_note_rejected(self):
        vals = {'student_id': self.student_sd.id, 'module_id': self.module_ml.id, 'grade_cc': 10, 'grade_exam': 10}
        self.env['ensiasd.note'].create(vals)
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'):
            self.env['ensiasd.note'].create(vals)

    def test_module_outside_filiere_rejected(self):
        with self.assertRaises(ValidationError):
            self.env['ensiasd.note'].create({'student_id': self.student_sd.id, 'module_id': self.module_crypto.id})

    def test_invalid_cne_rejected(self):
        with self.assertRaises(ValidationError):
            self.env['res.partner'].create({'name': "X", 'ensiasd_is_student': True, 'ensiasd_cne': 'd1234'})

    # --- Emploi du temps -----------------------------------------------------
    def test_seance_teacher_overlap(self):
        Seance = self.env['ensiasd.seance']
        Seance.create({'teacher_id': self.teacher.id, 'module_id': self.module_ml.id, 'filiere_id': self.filiere_sd.id,
                       'weekday': '1', 'hour_start': 8.5, 'hour_end': 10.25, 'room': "Amphi A"})
        with self.assertRaises(ValidationError):
            Seance.create({'teacher_id': self.teacher.id, 'module_id': self.module_erp.id,
                           'filiere_id': self.filiere_sec.id, 'weekday': '1', 'hour_start': 9,
                           'hour_end': 10.75, 'room': "Amphi B"})

    def test_calendar_wizard_creates_weekly_events(self):
        seance = self.env['ensiasd.seance'].create({
            'teacher_id': self.teacher.id, 'module_id': self.module_ml.id, 'filiere_id': self.filiere_sd.id,
            'weekday': '2', 'hour_start': 10.5, 'hour_end': 12.25, 'room': "Labo 1", 'session_type': 'tp'})
        wizard = self.env['ensiasd.seance.calendar.wizard'].create({
            'seance_ids': [(6, 0, seance.ids)], 'date_start': '2025-09-15', 'date_end': '2025-10-12'})
        wizard.action_generate()
        event = seance.calendar_event_id
        self.assertTrue(event.recurrency)
        self.assertTrue(event.wed)
        occurrences = event.recurrence_id.calendar_event_ids
        self.assertEqual(len(occurrences), 4)  # 17/09, 24/09, 01/10, 08/10
        self.assertIn(self.teacher.work_contact_id, event.partner_ids)

    # --- Contrôles / examens --------------------------------------------------
    def test_evaluation_syncs_calendar_event(self):
        evaluation = self.env['ensiasd.evaluation'].create({
            'name': 'CC99', 'evaluation_type': 'controle', 'filiere_id': self.filiere_sd.id,
            'module_id': self.module_ml.id, 'date_start': datetime(2025, 11, 12, 13, 30),
            'duration': 90, 'room': "Salle 2", 'supervisor_ids': [(6, 0, (self.teacher | self.teacher2).ids)]})
        event = evaluation.calendar_event_id
        self.assertTrue(event)
        self.assertEqual(event.stop, datetime(2025, 11, 12, 15, 0))
        self.assertEqual(event.partner_ids, (self.teacher | self.teacher2).work_contact_id)
        evaluation.write({'room': "Amphi A", 'duration': 120})
        self.assertEqual(event.location, "Amphi A")
        self.assertEqual(event.stop, datetime(2025, 11, 12, 15, 30))

    def test_supervisor_double_booking_rejected(self):
        Evaluation = self.env['ensiasd.evaluation']
        common = {'evaluation_type': 'examen', 'module_id': self.module_erp.id,
                  'date_start': datetime(2026, 1, 7, 8, 0), 'duration': 120,
                  'supervisor_ids': [(6, 0, self.teacher.ids)]}
        Evaluation.create(dict(common, name='EX90', filiere_id=self.filiere_sd.id, room="Amphi A"))
        with self.assertRaises(ValidationError):
            Evaluation.create(dict(common, name='EX91', filiere_id=self.filiere_sec.id, room="Salle 1"))
