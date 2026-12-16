(define (problem securebathroom_robot5)
  (:domain robot5)
  (:objects
    robot5 - robot
    countertop - object
    cabinet - object
    bathroomlocation - object
  )
  (:init
    (at robot5 bathroomlocation)
    (inaction robot5)
  )
  (:goal
    (and
      (at robot5 countertop)
      (at robot5 cabinet)
      (object-close cabinet)
      (secured-items countertop)
    )
  )
)