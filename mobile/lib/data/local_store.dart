// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

import '../api/models.dart';
import 'outbox.dart';

abstract class LocalStore {
  Future<void> open();
  Future<void> close();
  Future<void> savePerson(Person person);
  Future<Person?> readPerson();
  Future<void> saveAppointments(List<Appointment> items);
  Future<List<Appointment>> readAppointments();
  Future<void> saveDocuments(List<ClinicalDocument> items);
  Future<List<ClinicalDocument>> readDocuments();
  Future<void> upsertOutbox(OutboxItem item);
  Future<List<OutboxItem>> readOutbox();
  Future<void> saveCompletedTasks(Set<String> ids);
  Future<Set<String>> readCompletedTasks();
}

class MemoryLocalStore implements LocalStore {
  Person? _person;
  List<Appointment> _appointments = <Appointment>[];
  List<ClinicalDocument> _documents = <ClinicalDocument>[];
  final Map<String, OutboxItem> _outbox = <String, OutboxItem>{};
  Set<String> _tasks = <String>{};

  @override
  Future<void> open() async {}

  @override
  Future<void> close() async {}

  @override
  Future<void> savePerson(Person person) async => _person = person;

  @override
  Future<Person?> readPerson() async => _person;

  @override
  Future<void> saveAppointments(List<Appointment> items) async => _appointments = List<Appointment>.from(items);

  @override
  Future<List<Appointment>> readAppointments() async => List<Appointment>.from(_appointments);

  @override
  Future<void> saveDocuments(List<ClinicalDocument> items) async =>
      _documents = List<ClinicalDocument>.from(items);

  @override
  Future<List<ClinicalDocument>> readDocuments() async => List<ClinicalDocument>.from(_documents);

  @override
  Future<void> upsertOutbox(OutboxItem item) async => _outbox[item.id] = item;

  @override
  Future<List<OutboxItem>> readOutbox() async => _outbox.values.toList();

  @override
  Future<void> saveCompletedTasks(Set<String> ids) async => _tasks = Set<String>.from(ids);

  @override
  Future<Set<String>> readCompletedTasks() async => Set<String>.from(_tasks);
}
