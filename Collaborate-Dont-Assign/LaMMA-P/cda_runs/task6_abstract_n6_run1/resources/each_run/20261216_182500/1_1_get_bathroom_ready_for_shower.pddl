(define (problem get_bathroom_ready_for_shower)
  (:domain robot5)
  (:objects
    robot5 - robot
    towels - object
    soapbar - object
    cabinet - object
    bathroomShelf - object
  )
  (:init
    (at-location towels cabinet)
    (at-location soapbar cabinet)
    ; Removed (inaction robot5) to allow actions to be performed by robot5.
  )
  (:goal
    (and
      (at-location towels bathroomShelf)
      (at-location soapbar bathroomShelf)
    )
  )
)