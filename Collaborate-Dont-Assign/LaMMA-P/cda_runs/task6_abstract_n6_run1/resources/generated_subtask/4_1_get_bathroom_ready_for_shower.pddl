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
    (inaction robot5)
  )
  (:goal
    (and
      (at-location towels bathroomShelf)
      (at-location soapbar bathroomShelf)
    )
  )
)