// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

class Person {
  const Person({
    required this.personId,
    required this.role,
    required this.firstName,
    required this.lastName,
    this.medicalRecordNumber,
    this.birthDate,
    this.language = '',
  });

  final int personId;
  final String role;
  final String firstName;
  final String lastName;
  final String? medicalRecordNumber;
  final String? birthDate;
  final String language;

  String get displayName => '$firstName $lastName'.trim();

  factory Person.fromJson(Map<String, dynamic> json) {
    return Person(
      personId: json['person_id'] as int,
      role: json['role'] as String? ?? 'patient',
      firstName: json['first_name'] as String? ?? '',
      lastName: json['last_name'] as String? ?? '',
      medicalRecordNumber: json['medical_record_number'] as String?,
      birthDate: json['birth_date'] as String?,
      language: json['language'] as String? ?? '',
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
        'person_id': personId,
        'role': role,
        'first_name': firstName,
        'last_name': lastName,
        'medical_record_number': medicalRecordNumber,
        'birth_date': birthDate,
        'language': language,
      };
}

class Appointment {
  const Appointment({
    required this.appointmentId,
    required this.patientId,
    required this.providerId,
    required this.startsAt,
    required this.remarks,
    required this.createdAt,
  });

  final String appointmentId;
  final int patientId;
  final int providerId;
  final String startsAt;
  final String remarks;
  final String createdAt;

  factory Appointment.fromJson(Map<String, dynamic> json) {
    return Appointment(
      appointmentId: json['appointment_id'] as String,
      patientId: json['patient_id'] as int,
      providerId: json['provider_id'] as int,
      startsAt: json['starts_at'] as String,
      remarks: json['remarks'] as String? ?? '',
      createdAt: json['created_at'] as String? ?? '',
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
        'appointment_id': appointmentId,
        'patient_id': patientId,
        'provider_id': providerId,
        'starts_at': startsAt,
        'remarks': remarks,
        'created_at': createdAt,
      };
}

class ProviderRequest {
  const ProviderRequest({
    required this.documentId,
    required this.requestedBy,
    required this.status,
    this.decidedBy,
    this.requestedAt,
    this.decidedAt,
    this.decidedActor,
  });

  final int documentId;
  final int requestedBy;
  final String status;
  final int? decidedBy;
  final String? requestedAt;
  final String? decidedAt;
  final String? decidedActor;

  factory ProviderRequest.fromJson(Map<String, dynamic> json) {
    return ProviderRequest(
      documentId: json['document_id'] as int,
      requestedBy: json['requested_by'] as int,
      status: json['status'] as String? ?? 'pending',
      decidedBy: json['decided_by'] as int?,
      requestedAt: json['requested_at'] as String?,
      decidedAt: json['decided_at'] as String?,
      decidedActor: json['decided_actor'] as String?,
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
        'document_id': documentId,
        'requested_by': requestedBy,
        'status': status,
        'decided_by': decidedBy,
        'requested_at': requestedAt,
        'decided_at': decidedAt,
        'decided_actor': decidedActor,
      };
}

class ClinicalDocument {
  const ClinicalDocument({
    required this.documentId,
    required this.patientId,
    required this.providerId,
    required this.createdAt,
    required this.documentType,
    required this.summary,
    required this.text,
    this.request,
  });

  final int documentId;
  final int patientId;
  final int providerId;
  final String createdAt;
  final String documentType;
  final String summary;
  final String text;
  final ProviderRequest? request;

  bool get isPatientMessage => documentType == 'patient-message' || documentType == 'clinic-message';
  bool get isCheckIn => documentType == 'patient-check-in';

  factory ClinicalDocument.fromJson(Map<String, dynamic> json) {
    final req = json['request'];
    return ClinicalDocument(
      documentId: json['document_id'] as int,
      patientId: json['patient_id'] as int,
      providerId: json['provider_id'] as int,
      createdAt: json['created_at'] as String? ?? '',
      documentType: json['document_type'] as String? ?? '',
      summary: json['summary'] as String? ?? '',
      text: json['text'] as String? ?? '',
      request: req is Map<String, dynamic> ? ProviderRequest.fromJson(req) : null,
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
        'document_id': documentId,
        'patient_id': patientId,
        'provider_id': providerId,
        'created_at': createdAt,
        'document_type': documentType,
        'summary': summary,
        'text': text,
        'request': request?.toJson(),
      };
}

class ApiException implements Exception {
  ApiException(this.status, this.message);
  final int status;
  final String message;

  bool get unauthorized => status == 401;
  bool get conflict => status == 409;
  bool get serverError => status >= 500;

  @override
  String toString() => 'HTTP $status: $message';
}

class AiHealth {
  const AiHealth({required this.available, required this.backendEnabled});
  final bool available;
  final bool backendEnabled;
}
