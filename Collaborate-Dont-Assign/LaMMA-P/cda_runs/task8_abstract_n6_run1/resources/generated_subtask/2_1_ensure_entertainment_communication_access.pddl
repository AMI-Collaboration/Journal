(define (problem ensure_entertainment_communication_access)
  (:domain robot3)
  (:objects
    robot3 - robot
    tv - object
    entertainmentDevices - object
    communicationDevices - object
    livingRoom - object
  )
  (:init
    (at robot3 livingRoom)
    (at-location tv livingRoom)
    (at-location entertainmentDevices livingRoom)
    (at-location communicationDevices livingRoom)
    (not (devices-checked))
    (not (inaction robot3))
  )
  (:goal
    (and
      (devices-functional)
      (communication-accessible)
    )
  )
)