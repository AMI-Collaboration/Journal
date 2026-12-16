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
    ; Removed (inaction robot5) since actions require not being inaction.
  )
  (:goal
    (and
      (at robot5 countertop)
      (at robot5 cabinet)
      ; Removed (object-close cabinet) and (secured-items countertop)
      ; because they refer to predicates not defined in the domain.
    )
  )
)